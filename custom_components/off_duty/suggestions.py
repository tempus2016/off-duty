"""Spots devices that look like they need a rule, from what the recorder kept.

The matching is plain functions over rows. Only `read_history` and `read_power` touch the
database, and they have to run in the recorder's executor.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from math import ceil
from statistics import median
from typing import Any

from .const import (
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_MINUTES,
    CONF_RULE,
    CONF_WATTS,
    DEFAULT_MINUTES,
    RULE_FOLLOWS,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    WEEKDAYS,
)

UNAVAILABLE = "unavailable"
UNKNOWN = "unknown"

HISTORY_DAYS = 14
OFFLINE_DAYS = 7
DAY = 86400

# How long after its plug a device may take to be noticed as gone. Many integrations only ask
# their device every 30 or 60 seconds, and then wait for a time-out.
MATCH_SECONDS = 120
# "Unknown" between two outages: shorter than this is a device that is still away...
MIN_UNKNOWN = 60
# ...and so is this, for an entity that does say something at other times.
MIN_UNKNOWN_SAID = 2 * 3600
MIN_MATCHES = 3
# The share of the plug's switch-offs that took the device down with them...
MIN_PLUG_SHARE = 0.75
# ...and the share of the device's outages that the plug explains.
MIN_OUTAGE_SHARE = 0.5

MIN_OFFLINE_SHARE = 0.5
# With less than this on record, a normal day off looks the same as a device that is always off.
MIN_KNOWN_DAYS = 3
# This many devices of one integration that went away together have one cause: the integration, or what it
# connects through. Fewer can be one printer with its parts.
MIN_TOGETHER = 5
# How long after each other they may go. An integration often asks its devices one by one.
TOGETHER_SECONDS = 300
# The share of the integration's devices that has to be gone. Clients of a router do not count for it.
MIN_TOGETHER_SHARE = 0.75

# Power is compared per 5 minutes, the way Home Assistant's own statistics keep it.
SLOT_SECONDS = 300
MIN_POWER_OUTAGE = 2 * SLOT_SECONDS
MIN_SLOTS = 12  # an hour with the device there, and an hour without it
MIN_POWER_GAP = 2.0  # W
MAX_STANDBY = 20.0  # W; more is a meter for several things, such as the whole house

# A device that is off at the same time of day. Shorter outages are more like a nightly restart.
MIN_TIMES_OUTAGE = 2 * 3600
MAX_TIMES_OUTAGE = 20 * 3600
MIN_DAYS = 4
TIMES_SPREAD = 20  # minutes to either side
TIMES_STEP = 5  # minutes the suggested times are rounded up to
DAY_MINUTES = 1440

# Something else that is off whenever the device is: it has to be off for this long to count.
MIN_STATE = 600
# The device may need this long to be back after the other thing is on.
BACK_SECONDS = 600
# With hundreds of entities some go off together by chance. Unless both are the same device, more has to agree.
STRICT_MATCHES = 5
STRICT_DAYS = 3
STRICT_SHARE = 0.9

# A device that goes with the sun starts and ends its outages this close to sunset and sunrise, in minutes.
SUN_NEAR = 90
# Clouds make a solar inverter stop earlier or later than the day before.
SUN_SPREAD = 30
# Times of day that differ less than this from day to day were set by a clock.
CLOCK_EXACT = 3

# A device that is switched off at no fixed time: gone for 10 minutes or more on this many different days.
MIN_NETWORK_DAYS = 3

# A device to watch: one that was never gone this long, in at least this many days on record.
MIN_WATCH_DAYS = 7
MIN_WATCH_OUTAGE = 600

# What makes a device one to watch, strongest first. The first four are the device classes Home Assistant
# has for binary sensors that warn about danger to people or the house. `safety`, `problem` and `tamper`
# are left out: integrations use those for anything, and most contact sensors have a tamper switch.
WATCH_CLASSES = ("smoke", "carbon_monoxide", "gas", "moisture")
# Home Assistant has no device class for a freezer, so here the name has to say it. Only for a device
# that measures a temperature, and only these words, in the languages Off Duty is translated to.
COLD_NAMES = {
    "freezer": (
        "freezer",
        "gefrier",
        "tiefkühl",
        "congelador",
        "congélateur",
        "congelateur",
        "congelatore",
        "vriezer",
        "diepvries",
        "zamrażark",
        "морозил",
        "dondurucu",
        "冰柜",
        "冷冻",
        "frys",
        "pakastin",
        "mrazák",
        "mraznič",
        "fagyasztó",
        "冷凍",
        "냉동",
    ),
    "fridge": (
        "fridge",
        "refrigerator",
        "kühlschrank",
        "nevera",
        "frigorífico",
        "frigo",
        "réfrigérateur",
        "koelkast",
        "lodówk",
        "geladeira",
        "холодильник",
        "buzdolab",
        "冰箱",
        "kylskåp",
        "køleskab",
        "kjøleskap",
        "jääkaappi",
        "lednic",
        "ledničk",
        "chladnič",
        "hűtőszekrény",
        "冷蔵庫",
        "냉장고",
    ),
}
# A router, an extender or an access point: other devices reach the network through it.
NETWORK = "network"
WATCH_SIGNALS = (*WATCH_CLASSES, *COLD_NAMES, NETWORK)

# The chart of a suggestion goes to the panel and into the store: the newest periods of each lane only.
MAX_CHART_SPANS = 40

_CHUNK = 200


def cold_name(names: Iterable[str]) -> str | None:
    """`freezer` or `fridge` when one of the names says so. A fridge freezer is a freezer."""
    text = " ".join(names).casefold()
    return next((kind for kind, words in COLD_NAMES.items() if any(word in text for word in words)), None)


def counts_clients(key: str | None) -> bool:
    """Whether the translation key of a sensor says that it counts the clients of a router or access point.

    `device_clients`, `connected_wifi_clients`, `clients_total`, `mesh_client_num`. Not what is about one client of
    it, such as `client_bandwidth_rx`.
    """
    words = (key or "").split("_")
    return "clients" in words or ("client" in words and not {"num", "count"}.isdisjoint(words))


@dataclass(frozen=True)
class Change:
    """A recorded state that differs from the one before it, or what an attribute says (`Said` in rules.py). `prev` is None for the first one."""

    at: float
    state: Any
    prev: Any


@dataclass(frozen=True)
class Span:
    """A time something was off or unavailable. `end` is None while it still is."""

    start: float
    end: float | None

    def lasted(self, now: float) -> float:
        return self.until(now) - self.start

    def until(self, now: float) -> float:
        return now if self.end is None else self.end


@dataclass(frozen=True)
class Pair:
    """How well a plug explains when a device goes offline."""

    entity: str
    matched: int
    total: int
    seconds: int  # the slowest of the matches
    typical: float
    low: int = 0  # the fastest of the matches, in seconds
    others: int = 0  # outages of 2 minutes or more that began without the plug

    @property
    def rank(self) -> tuple[float, float]:
        return (-self.matched / self.total, self.typical)


@dataclass(frozen=True)
class Source:
    """An entity of something else, and the state in which it would say that a device is off."""

    entity: str
    state: str
    lag: float  # how many seconds it may be earlier or later than the device
    same: bool = False  # it is about the device itself: a router that tracks it, or a second integration of it
    follows: str | None = None  # the watched device whose "off duty" sensor this is


@dataclass(frozen=True)
class Slot:
    """The lowest and highest power in 5 minutes, in W. And the mean, where the statistics have one."""

    at: float
    low: float
    high: float
    mean: float | None = None


@dataclass(frozen=True)
class Meter:
    """How well a plug's power explains when a device goes offline."""

    entity: str
    watts: float
    matched: int
    total: int
    left: float  # the part of its power that is left while the device is offline

    @property
    def rank(self) -> tuple[float, float]:
        return (-self.matched / self.total, self.left)


def spans(changes: Iterable[Change], state: str, after: str | None = None) -> list[Span]:
    """The times spent in `state`. With `after`, only those entered straight from that state."""
    found: list[Span] = []
    start: float | None = None
    for change in changes:
        if change.state == state:
            if start is None and (after is None or change.prev == after):
                start = change.at
        elif start is not None:
            found.append(Span(start, change.at))
            start = None
    if start is not None:
        found.append(Span(start, None))
    return found


def without_unknown(changes: Iterable[Change]) -> list[Change]:
    """The changes as if "unknown" was never recorded: on, unknown, off is a change from on to off."""
    kept: list[Change] = []
    for change in changes:
        if change.state == UNKNOWN or (kept and kept[-1].state == change.state):
            continue
        prev = kept[-1].state if kept else None if change.prev == UNKNOWN else change.prev
        kept.append(Change(change.at, change.state, prev))
    return kept


def _there_or_away(changes: Iterable[Change]) -> list[Change]:
    """Leave out each "unknown" that is only a moment in an outage.

    A device whose entity is unknown is there: a button that was never pressed says nothing else, for months.
    But while a device is away, a restart or a new try can make its entities unknown before they are unavailable again.
    """
    changes = list(changes)
    says = any({c.state, c.prev} - {UNAVAILABLE, UNKNOWN, None} for c in changes)
    shortest = MIN_UNKNOWN_SAID if says else MIN_UNKNOWN
    kept: list[Change] = []
    for change in changes:
        if (
            change.state == UNAVAILABLE
            and change.prev == UNKNOWN
            and len(kept) > 1
            and kept[-1].state == UNKNOWN
            and kept[-2].state == UNAVAILABLE
            and change.at - kept[-1].at < shortest
        ):
            kept.pop()
        else:
            kept.append(change)
    return kept


def outages(changes: Iterable[Change], unavailable_since: float | None) -> list[Span]:
    """When an entity was unavailable. `unavailable_since` is what it is now, history or not."""
    found = spans(_there_or_away(changes), UNAVAILABLE)
    if unavailable_since is not None and (not found or found[-1].end is not None):
        found.append(Span(unavailable_since, None))
    return found


def match_plug(entity: str, offs: list[Span], down: list[Span], now: float) -> Pair | None:
    """Check whether a device goes offline each time a plug is switched off."""
    delays: list[float] = []
    explained: set[Span] = set()
    total = 0
    starts = [d.start for d in down]
    for off in offs:
        if off.lasted(now) < MATCH_SECONDS:
            continue  # too short to have been noticed, or too recent to tell
        # Outages follow each other, so only the last one that began before it can still go on.
        at = bisect_left(starts, off.start)
        if at and down[at - 1].until(now) > off.start:
            continue  # it was offline already, so this one says nothing
        total += 1
        drop = down[at] if at < len(down) else None
        if drop is None or drop.start > off.start + MATCH_SECONDS:
            continue
        if drop.end is not None and (off.end is None or drop.end < off.end):
            continue  # it came back while the plug was still off: something else powers it
        delays.append(drop.start - off.start)
        explained.add(drop)
    if len(delays) < MIN_MATCHES or len(delays) / total < MIN_PLUG_SHARE:
        return None
    # Short outages the plug does not explain, such as a reload, say nothing.
    others = sum(1 for d in down if d not in explained and d.lasted(now) >= MATCH_SECONDS)
    if len(explained) / (len(explained) + others) < MIN_OUTAGE_SHARE:
        return None
    return Pair(
        entity, len(delays), total, max(1, round(max(delays))), median(delays), max(1, round(min(delays))), others
    )


def off_spans(changes: list[Change], state: str) -> list[Span]:
    """When an entity was in this state. While it was unavailable its last state counts, as in a rule."""
    kept = [change for change in changes if change.state != UNAVAILABLE]
    found = spans(kept, state)
    # One that was off already when the record begins: nobody knows since when.
    return found[1:] if kept and kept[0].state == state else found


def match_state(source: Source, offs: list[Span], down: list[Span], now: float) -> Pair | None:
    """Check whether a device goes offline and comes back together with something else.

    Unlike a plug, the other thing is not the cause, so it may be a little later than the device. And both have to
    come back together: one that stays off for longer would keep the device unloaded while it is in use.
    """
    least = max(MIN_STATE, 2 * source.lag)
    delays: list[float] = []
    explained: set[Span] = set()
    total = 0
    starts = [d.start for d in down]
    for off in offs:
        if off.lasted(now) < least:
            continue
        at = bisect_left(starts, off.start - source.lag)
        if at and down[at - 1].until(now) > off.start:
            continue  # it was offline already, so this one says nothing
        total += 1
        drop = down[at] if at < len(down) else None
        if drop is None or drop.start > off.start + source.lag:
            continue
        late = (drop.end or now) - (off.end or now)
        # One of the two is still off: too early to tell, unless the other is back for too long already.
        if late < -source.lag or late > BACK_SECONDS:
            continue
        delays.append(abs(drop.start - off.start))
        explained.add(drop)
    others = sum(1 for d in down if d not in explained and d.lasted(now) >= least)
    matches, share, rest = (
        (MIN_MATCHES, MIN_PLUG_SHARE, MIN_OUTAGE_SHARE) if source.same else (STRICT_MATCHES, STRICT_SHARE, STRICT_SHARE)
    )
    if len(delays) < matches or len(delays) / total < share or len(delays) / (len(delays) + others) < rest:
        return None
    if not source.same and len({int(d.start // DAY) for d in explained}) < STRICT_DAYS:
        return None
    return Pair(source.entity, len(delays), total, max(1, round(max(delays))), median(delays), others=others)


def long_outages(down: list[Span], now: float) -> list[Span]:
    """The outages that last long enough to compare with the power."""
    return [d for d in down if d.lasted(now) >= MIN_POWER_OUTAGE]


def match_power(entity: str, slots: list[Slot], down: list[Span], now: float) -> Meter | None:
    """Check whether a plug draws clearly less power whenever a device is offline.

    That is how a TV behind a plug that is always on looks: it draws next to nothing in standby.
    """
    if len(long_outages(down, now)) < MIN_MATCHES:
        return None
    during: dict[Span, list[Slot]] = {}
    there: list[Slot] = []
    starts = [d.start for d in down]
    for slot in slots:
        end = slot.at + SLOT_SECONDS
        # Outages follow each other, so only the last one that began by now can touch this slot.
        # Around an outage the power changes before the device is noticed as gone or back.
        near = bisect_left(starts, end + MIN_POWER_OUTAGE) - 1
        if near < 0 or slot.at >= down[near].until(now) + MIN_POWER_OUTAGE:
            there.append(slot)
            continue
        last = bisect_right(starts, slot.at) - 1
        if last >= 0 and end <= down[last].until(now) and down[last].lasted(now) >= MIN_POWER_OUTAGE:
            during.setdefault(down[last], []).append(slot)
    gone = [slot for part in during.values() for slot in part]
    if len(gone) < MIN_SLOTS or len(there) < MIN_SLOTS:
        return None
    idle = _share_below([slot.high for slot in gone], 0.9)
    busy = _share_below([slot.low for slot in there], 0.1)
    if idle < -1:
        # Not a plug with a device behind it: a battery or a solar meter, which counts both ways.
        return None
    idle = max(0.0, idle)
    if idle > MAX_STANDBY or busy - idle < MIN_POWER_GAP or busy < 2 * idle:
        return None
    # Close to idle, so a dark scene on a TV is not taken for standby.
    watts = ceil(2 * (idle + min(10.0, max(1.0, (busy - idle) / 5)))) / 2
    seen = during.values()
    matched = sum(1 for part in seen if _share_below([slot.high for slot in part], 0.5) < watts)
    if matched < MIN_MATCHES or matched / len(seen) < MIN_PLUG_SHARE:
        return None
    return Meter(entity, watts, matched, len(seen), idle / busy)


@dataclass(frozen=True)
class Habit:
    """The time of day at which a device is usually offline."""

    start: str
    end: str
    days: list[str] | None  # None is every day
    matched: int
    total: int
    others: int = 0  # outages of 2 hours or more at other times of day


def _minute(at: datetime) -> float:
    return at.hour * 60 + at.minute + at.second / 60


def _apart(minute: float, other: float) -> float:
    """Minutes from `other` to `minute`, the short way round the clock."""
    return (minute - other + DAY_MINUTES / 2) % DAY_MINUTES - DAY_MINUTES / 2


def match_times(down: list[Span], now: float, tz: tzinfo, min_days: int = MIN_DAYS) -> Habit | None:
    """Check whether a device goes offline, and comes back, at about the same time on most days.

    `min_days` is how many days have to agree. Less than the usual number only for what Off Duty saw itself.
    """
    long = [
        (datetime.fromtimestamp(d.start, tz), datetime.fromtimestamp(d.end, tz))
        for d in down
        if d.end is not None and MIN_TIMES_OUTAGE <= d.end - d.start <= MAX_TIMES_OUTAGE
    ]
    if len(long) < min_days:
        return None

    def like(middle: tuple[datetime, datetime]) -> list[tuple[datetime, datetime]]:
        return [
            one
            for one in long
            if all(abs(_apart(_minute(a), _minute(b))) <= TIMES_SPREAD for a, b in zip(one, middle, strict=True))
        ]

    middle = max(long, key=lambda one: len(like(one)))
    same = like(middle)
    # One that is still going on may well end on time.
    others = sum(1 for d in down if d.lasted(now) >= MIN_TIMES_OUTAGE and d.end is not None) - len(same)
    if len(same) / (len(same) + others) < MIN_OUTAGE_SHARE:
        return None
    # The latest of both: unloading a device that is still in use is worse than doing it late, and
    # a device that is not back yet at the end of the period would give an alert.
    first, last = (
        ceil((_minute(m) + max(_apart(_minute(one[i]), _minute(m)) for one in same)) / TIMES_STEP)
        * TIMES_STEP
        % DAY_MINUTES
        for i, m in enumerate(middle)
    )
    # The day the period starts on. Around midnight that is not always the day the device went offline.
    dates = {(one[0] + timedelta(minutes=(first - _minute(one[0])) % DAY_MINUTES)).date() for one in same}
    ended = datetime.fromtimestamp(now, tz) - timedelta(minutes=(last - first) % DAY_MINUTES + first)
    seen = [min(dates) + timedelta(days=i) for i in range((max(*dates, ended.date()) - min(dates)).days + 1)]
    week, weekend = ([d for d in seen if (d.weekday() >= 5) == late] for late in (False, True))
    if not week or not weekend:
        return None  # too early to tell whether it is every day

    def share(some: list[date]) -> float:
        return sum(d in dates for d in some) / len(some)

    if min(share(week), share(weekend)) >= 0.5:
        chosen, days = seen, None
    elif share(week) > share(weekend):
        chosen, days = week, WEEKDAYS[:5]
    else:
        chosen, days = weekend, WEEKDAYS[5:]
    matched = sum(d in dates for d in chosen)
    if matched < min_days or matched / len(chosen) < MIN_PLUG_SHARE:
        return None
    return Habit(_clock(first), _clock(last), days, matched, len(chosen), others)


@dataclass(frozen=True)
class SunHabit:
    """A device that is offline from about sunset to about sunrise."""

    start: int  # minutes from sunset, negative for before it
    end: int  # minutes from sunrise
    matched: int
    total: int
    others: int


def match_sun(
    down: list[Span], sunsets: list[datetime], sunrises: list[datetime], now: float, tz: tzinfo
) -> SunHabit | None:
    """Check whether a device goes offline around sunset and comes back around sunrise, on most nights.

    Around midsummer and midwinter the sun hardly moves in two weeks, so a clock looks much the same. The clock wins
    when its times are the same to a few minutes, or when they fit better than the sun and are not close to it.
    """
    nights: list[tuple[float, float]] = []
    for sunset in sunsets:
        if sunrise := next((s for s in sunrises if s > sunset), None):
            nights.append((sunset.timestamp(), sunrise.timestamp()))
    ended = [d for d in down if d.end is not None and d.lasted(now) >= MIN_TIMES_OUTAGE]
    fits: dict[tuple[float, float], tuple[Span, float, float]] = {}
    for outage in ended:
        for night in nights:
            early, late = (outage.start - night[0]) / 60, ((outage.end or now) - night[1]) / 60
            if abs(early) <= SUN_NEAR and abs(late) <= SUN_NEAR:
                fits[night] = (outage, early, late)
    if len(fits) < MIN_DAYS:
        return None
    middles = [median(fit[i] for fit in fits.values()) for i in (1, 2)]
    same = {
        night: fit for night, fit in fits.items() if all(abs(fit[i + 1] - middles[i]) <= SUN_SPREAD for i in range(2))
    }
    if len(same) < MIN_DAYS:
        return None
    outside = len(ended) - len(same)
    if len(same) / (len(same) + outside) < MIN_OUTAGE_SHARE:
        return None
    # Every night since the first one, the weekend too: a device that is only used on workdays goes by the clock.
    since = min(same)
    seen = [night for night in nights if night >= since and night[1] + SUN_NEAR * 60 <= now]
    late = {datetime.fromtimestamp(night[0], tz).weekday() >= 5 for night in seen}
    if len(late) < 2 or len(same) / max(len(seen), len(same)) < MIN_PLUG_SHARE:
        return None

    def spread(minutes: list[float]) -> float:
        middle = median(minutes)
        return sum(abs(m - middle) for m in minutes) / len(minutes)

    starts, ends = ([datetime.fromtimestamp(at, tz) for at in side] for side in zip(*same, strict=True))
    clock = 0.0
    for offset, times in ((1, starts), (2, ends)):
        # The time of day of each outage, from the time of day of the sun: no jump at midnight.
        first = _minute(times[0])
        clock += spread(
            [_apart(_minute(at), first) + fit[offset] for at, fit in zip(times, same.values(), strict=True)]
        )
    sun = sum(spread([fit[i] for fit in same.values()]) for i in (1, 2))
    close = all(abs(middle) <= SUN_NEAR / 2 for middle in middles)
    if clock <= CLOCK_EXACT or (clock <= sun and not close):
        return None
    # The latest of both, as for the times of day.
    begin, end = (ceil(max(fit[i] for fit in same.values()) / TIMES_STEP) * TIMES_STEP for i in (1, 2))
    return SunHabit(begin, end, len(same), max(len(seen), len(same)), outside)


def sun_spans(
    habit: SunHabit, sunsets: list[datetime], sunrises: list[datetime], start: float, now: float
) -> list[Span]:
    """The hours of a rule with these offsets on each night between `start` and `now`."""
    found: list[Span] = []
    for sunset in sunsets:
        if sunrise := next((s for s in sunrises if s > sunset), None):
            span = Span(sunset.timestamp() + habit.start * 60, sunrise.timestamp() + habit.end * 60)
            if start < (span.end or now) and span.start < now:
                found.append(span)
    return found


def habit_spans(habit: Habit, start: float, now: float, tz: tzinfo) -> list[Span]:
    """The hours of a habit on each of its days between `start` and `now`."""
    first, last = (time.fromisoformat(clock) for clock in (habit.start, habit.end))
    day = datetime.fromtimestamp(start, tz).date() - timedelta(days=1)
    found: list[Span] = []
    while day <= datetime.fromtimestamp(now, tz).date():
        if habit.days is None or WEEKDAYS[day.weekday()] in habit.days:
            begin = datetime.combine(day, first, tz).timestamp()
            end = datetime.combine(day + timedelta(days=last <= first), last, tz).timestamp()
            if end > start and begin < now:
                found.append(Span(begin, end))
        day += timedelta(days=1)
    return found


def low_power(slots: list[Slot], watts: float) -> list[Span]:
    """The times a plug drew less than `watts`, from its 5-minute statistics."""
    found: list[Span] = []
    for slot in slots:
        if slot.high >= watts:
            continue
        if found and found[-1].end == slot.at:
            found[-1] = Span(found[-1].start, slot.at + SLOT_SECONDS)
        else:
            found.append(Span(slot.at, slot.at + SLOT_SECONDS))
    return found


def chart(start: float, now: float, down: list[Span], against: list[Span] | None = None) -> dict[str, Any]:
    """What the panel draws to show why: when the device was offline, and the plug's periods to compare with.

    Whole seconds, cut to `start`..`now`, and at most MAX_CHART_SPANS periods per lane. When there are more,
    the chart begins later, so that it never shows a quiet time that was not quiet.
    """
    lanes = [[s for s in spans_ if s.until(now) > start and s.start < now] for spans_ in (down, against or [])]
    start = max([start, *(lane[-MAX_CHART_SPANS].start for lane in lanes if len(lane) > MAX_CHART_SPANS)])
    cut = [
        [
            [int(max(s.start, start)), None if s.end is None or s.end >= now else int(s.end)]
            for s in lane
            if s.until(now) > start
        ]
        for lane in lanes
    ]
    return {"start": int(start), "end": int(now), "down": cut[0], **({} if against is None else {"against": cut[1]})}


def _clock(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def _share_below(values: list[float], share: float) -> float:
    """The value that this share of the values does not exceed."""
    return sorted(values)[min(len(values) - 1, int(len(values) * share))]


def offline_share(down: list[Span], now: float, days: int) -> float:
    """The part of the last `days` days that was spent unavailable, from 0 to 1."""
    start = now - days * DAY
    lost = sum(max(0.0, (now if d.end is None else d.end) - max(d.start, start)) for d in down)
    return min(1.0, lost / (days * DAY))


@dataclass(frozen=True)
class Candidate:
    """A device that has no rule, and what is needed to judge it."""

    device_id: str
    entities: dict[str, float | None]  # entity id -> unavailable since, or None when it is available
    plugs: frozenset[str]  # the plugs that could power it
    judge_offline: bool
    meters: frozenset[str] = frozenset()  # the power sensors that could measure it
    watch: str | None = None  # why it looks like a device that must stay on: one of WATCH_SIGNALS
    # A device of a hub. Off Duty never unloads a hub, so there is no off-duty rule to suggest for it.
    only_watch: bool = False
    # Entity id -> since when it has been in the state it is in now, for the ones that are available.
    # The recorder may have deleted that state by now: a smoke alarm says "clear" for months.
    seen: tuple[tuple[str, float], ...] = ()
    # Home Assistant knows its address on the network, so a ping can tell whether it is there.
    has_host: bool = False
    # What else in the house could say that it is off.
    sources: tuple[Source, ...] = ()
    # It has nothing but a tracker, such as a client of a router: a rule would do nothing for it. It is only
    # looked at to see whether its whole integration is gone.
    only_tracked: bool = False
    entry_id: str = ""

    def down(self, history: dict[str, list[Change]]) -> list[list[Span]]:
        """When each of its entities was unavailable."""
        return [outages(history.get(entity, []), since) for entity, since in self.entities.items()]

    def known_since(self, history: dict[str, list[Change]], now: float) -> float:
        """The first thing on record. What was purged says nothing, neither good nor bad."""
        starts = [history[entity][0].at if history.get(entity) else since for entity, since in self.entities.items()]
        return min((at for at in starts if at is not None), default=now)


def suggest(
    candidates: Iterable[Candidate],
    history: dict[str, list[Change]],
    now: float,
    days: int,
    power: dict[str, list[Slot]] | None = None,
    tz: tzinfo = UTC,
    sun: tuple[list[datetime], list[datetime]] = ([], []),
    said: dict[str, list[Change]] | None = None,
) -> list[dict[str, Any]]:
    """The devices worth a suggestion, each with the evidence for it."""
    power = power or {}
    said = said or {}  # the states of everything in `sources`
    offline_days = min(OFFLINE_DAYS, days)
    window = now - days * DAY
    offs = {
        plug: spans(without_unknown(history[plug]), "off", after="on")
        for plug in {p for c in candidates for p in c.plugs} & set(history)
    }
    found: list[dict[str, Any]] = []
    for device in candidates:
        down = device.down(history)
        if device.only_watch:
            if item := _watch(device, down, history, now, days):
                found.append(item)
            continue
        if device.only_tracked:
            if device.judge_offline and (item := _offline(device, down, history, now, offline_days)):
                found.append(item)
            continue
        # What is on record of the device. The chart begins there: before it, nothing is known.
        since = max(window, device.known_since(history, now))
        pairs = [
            (pair, gone)
            for gone in down
            if len(gone) >= MIN_MATCHES
            for plug in device.plugs & set(offs)
            if len(offs[plug]) >= MIN_MATCHES and (pair := match_plug(plug, offs[plug], gone, now))
        ]
        if pairs:
            best, gone = min(pairs, key=lambda p: (p[0].rank, p[0].entity))
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "plug",
                    "entity": best.entity,
                    "matched": best.matched,
                    "total": best.total,
                    "seconds": best.seconds,
                    "days": days,
                    "low": best.low,
                    "others": best.others,
                    "chart": chart(since, now, gone, offs[best.entity]),
                }
            )
            continue
        meters = [
            (meter, gone)
            for gone in down
            for entity in device.meters & set(power)
            if (meter := match_power(entity, power[entity], gone, now))
        ]
        if meters:
            clearest, gone = min(meters, key=lambda m: (m[0].rank, m[0].entity))
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "power",
                    "entity": clearest.entity,
                    "watts": clearest.watts,
                    "matched": clearest.matched,
                    "total": clearest.total,
                    "days": days,
                    "chart": chart(since, now, gone, low_power(power[clearest.entity], clearest.watts)),
                }
            )
            continue
        twins = [
            (source, pair, gone, offs_of)
            for gone in down
            if len(gone) >= MIN_MATCHES
            for source in device.sources
            if source.entity in said
            and len(offs_of := off_spans(said[source.entity], source.state)) >= MIN_MATCHES
            and (pair := match_state(source, offs_of, gone, now))
        ]
        if twins:
            # What is about the device itself goes first.
            source, pair, gone, offs_of = min(twins, key=lambda t: (not t[0].same, t[1].rank, t[1].entity))
            what = (
                {"kind": "follows", "device": source.follows}
                if source.follows
                else {"kind": "state", "entity": source.entity, "state": source.state}
            )
            found.append(
                {
                    "device_id": device.device_id,
                    **what,
                    "matched": pair.matched,
                    "total": pair.total,
                    "days": days,
                    "others": pair.others,
                    "chart": chart(since, now, gone, offs_of),
                }
            )
            continue
        # One entity that still works means the device is there, here and below.
        nights = [(night, gone) for gone in down if (night := match_sun(gone, *sun, now, tz))]
        if nights and len(nights) == len(down):
            night, gone = min(nights, key=lambda n: n[0].matched / n[0].total)
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "sun",
                    "start_offset": night.start,
                    "end_offset": night.end,
                    "matched": night.matched,
                    "total": night.total,
                    "days": days,
                    "others": night.others,
                    "chart": chart(since, now, gone, sun_spans(night, *sun, since, now)),
                }
            )
            continue
        habits = [match_times(gone, now, tz) for gone in down]
        if habits and None not in habits:
            habit, gone = min(
                ((h, gone) for h, gone in zip(habits, down, strict=True) if h), key=lambda h: h[0].matched / h[0].total
            )
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "times",
                    "start": habit.start,
                    "end": habit.end,
                    "weekdays": habit.days,
                    "matched": habit.matched,
                    "total": habit.total,
                    "days": days,
                    "others": habit.others,
                    "chart": chart(since, now, gone, habit_spans(habit, since, now, tz)),
                }
            )
            continue
        if device.judge_offline and (item := _offline(device, down, history, now, offline_days)):
            found.append(item)
        elif item := _network(device, down, since, now, days, tz):
            found.append(item)
        # Last: a device that is sometimes offline is one for the kinds above, not one that must stay on.
        elif item := _watch(device, down, history, now, days):
            found.append(item)
    return found


def _offline(
    device: Candidate, down: list[list[Span]], history: dict[str, list[Change]], now: float, offline_days: int
) -> dict[str, Any] | None:
    """A device that was unavailable for most of the last days."""
    # Only the days on record count: the recorder may have deleted what came before a restart.
    known_days = min(offline_days, (now - device.known_since(history, now)) / DAY)
    if known_days < min(MIN_KNOWN_DAYS, offline_days):
        return None
    least = min(down, key=lambda gone: offline_share(gone, now, offline_days), default=[])
    lost = offline_share(least, now, offline_days) * offline_days
    share = min(1.0, lost / known_days)
    if share < MIN_OFFLINE_SHARE:
        return None
    return {
        "device_id": device.device_id,
        "kind": "offline",
        "percent": round(share * 100),
        "days": round(known_days),
        "chart": chart(now - known_days * DAY, now, least),
        # Its longest outage: see `together`, which takes this out again.
        "away": max(least, key=lambda gone: (gone.end or now) - gone.start),
    }


def together(
    candidates: Iterable[Candidate], items: list[dict[str, Any]], now: float
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """The suggestions without the ones that have one cause, and those causes: config entry id -> since and devices.

    When most devices of an integration went away at the same moment, the integration is what went wrong. Once
    they are back there is nothing left to say about it, so then they are left out as well.
    """
    candidates = list(candidates)
    known = {c.device_id: c for c in candidates}
    judged: dict[str, list[Candidate]] = {}
    for candidate in candidates:
        if candidate.judge_offline and not candidate.only_watch:
            judged.setdefault(candidate.entry_id, []).append(candidate)
    away: dict[str, list[tuple[float, float | None, str]]] = {}
    for item in items:
        if item["kind"] == "offline":
            span = item["away"]
            away.setdefault(known[item["device_id"]].entry_id, []).append((span.start, span.end, item["device_id"]))

    explained: set[str] = set()
    causes: dict[str, dict[str, Any]] = {}
    for entry_id, spans_of in away.items():
        spans_of.sort(key=lambda span: span[0])
        starts = [start for start, _, _ in spans_of]
        # The most that went within a few minutes.
        first, last = max(
            ((i, bisect_right(starts, start + TOGETHER_SECONDS)) for i, start in enumerate(starts)),
            key=lambda found: found[1] - found[0],
        )
        group = spans_of[first:last]
        gone = {device_id for _, _, device_id in group}
        # Old phones of a router stay away for ever. While the router itself is there, nothing is wrong.
        counted = [c for c in judged[entry_id] if not c.only_tracked] or judged[entry_id]
        if len(gone) < MIN_TOGETHER or sum(c.device_id in gone for c in counted) < MIN_TOGETHER_SHARE * len(counted):
            continue
        explained |= gone
        still = [device_id for _, end, device_id in group if end is None]
        if len(still) >= MIN_TOGETHER:
            causes[entry_id] = {"since": starts[first], "devices": still}
    left = [
        {k: v for k, v in item.items() if k != "away"}
        for item in items
        if item["device_id"] not in explained and not known[item["device_id"]].only_tracked
    ]
    return left, causes


def _network(
    device: Candidate, down: list[list[Span]], since: float, now: float, days: int, tz: tzinfo
) -> dict[str, Any] | None:
    """A device that goes offline now and then, and nothing says why: a ping can still tell when it is off.

    Not for one that looks like it must stay on: there an outage is the thing to know about.
    """
    if not device.has_host or device.watch is not None:
        return None
    # One entity that still works means the device is there.
    gone = min((long_outages(spans, now) for spans in down), key=len, default=[])
    if len({datetime.fromtimestamp(span.start, tz).date() for span in gone}) < MIN_NETWORK_DAYS:
        return None
    # Something that stopped happening needs no rule.
    if (gone[-1].end or now) < now - OFFLINE_DAYS * DAY:
        return None
    return {
        "device_id": device.device_id,
        "kind": "network",
        "times": len(gone),
        "days": days,
        "chart": chart(since, now, gone),
    }


def _watch(
    device: Candidate, down: list[list[Span]], history: dict[str, list[Change]], now: float, days: int
) -> dict[str, Any] | None:
    """A device worth watching that was never offline, as far as the record goes."""
    if device.watch is None:
        return None
    seen = dict(device.seen)
    since = now
    # As for a device that must stay on: it is missing only when all of its entities are gone. So one
    # entity that was always there is enough, but only for as long as that entity itself is on record:
    # one that was added yesterday says nothing about last week.
    for entity, gone in zip(device.entities, down, strict=True):
        if any(d.lasted(now) >= MIN_WATCH_OUTAGE for d in gone):
            continue
        starts = [history[entity][0].at] if history.get(entity) else []
        since = min([since, *starts, *([seen[entity]] if entity in seen else [])])
    known_days = min(days, (now - since) / DAY)
    if known_days < MIN_WATCH_DAYS:
        return None
    return {"device_id": device.device_id, "kind": "watch", "signal": device.watch, "days": int(known_days)}


def read_history(
    hass: Any, devices: list[str], plugs: list[str], start: float, unknown: bool = False
) -> dict[str, list[Change]]:
    """State changes since `start`: in and out of unavailable for `devices`, all of them for `plugs`.

    With `unknown`, that state is read as well: a button that was never pressed is unknown while it is there.

    Each list begins with the last state from before `start`, when the recorder still has it. Without it,
    an outage that was going on already would seem to begin at the next restart.

    The database does the filtering, so a sensor that changes every second costs no memory here.
    """
    # Not at the top: without the recorder, its requirements may be missing.
    from homeassistant.components.recorder.db_schema import States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import and_, func, or_, select
    from sqlalchemy.orm import aliased

    def said(table: Any) -> list[Any]:
        return [table.state.is_not(None), *([] if unknown else [table.state != "unknown"])]

    earlier = aliased(States)
    history: dict[str, list[Change]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for entities, outages_only in ((devices, True), (plugs, False)):
            for first in range(0, len(entities), _CHUNK):
                rows = (
                    select(
                        StatesMeta.entity_id,
                        States.last_updated_ts.label("at"),
                        States.state,
                        func.lag(States.state)
                        .over(partition_by=States.metadata_id, order_by=(States.last_updated_ts, States.state_id))
                        .label("prev"),
                    )
                    .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                    .where(StatesMeta.entity_id.in_(entities[first : first + _CHUNK]))
                    .where(States.last_updated_ts >= start)
                    # Neither says whether the device is there.
                    .where(*said(States))
                    .subquery()
                )
                changed = rows.c.state != rows.c.prev
                if outages_only:
                    changed = and_(changed, or_(rows.c.state == UNAVAILABLE, rows.c.prev == UNAVAILABLE))
                query = (
                    select(rows.c.entity_id, rows.c.at, rows.c.state, rows.c.prev)
                    .where(or_(rows.c.prev.is_(None), changed))
                    .order_by(rows.c.entity_id, rows.c.at)
                )
                for entity_id, at, state, prev in session.execute(query):
                    history.setdefault(entity_id, []).append(Change(at, state, prev))
                last = (
                    select(func.max(earlier.last_updated_ts))
                    .where(earlier.metadata_id == StatesMeta.metadata_id, earlier.last_updated_ts < start)
                    .where(*said(earlier))
                    .correlate(StatesMeta)
                    .scalar_subquery()
                )
                before = (
                    select(StatesMeta.entity_id, States.last_updated_ts, States.state)
                    .join(States, and_(States.metadata_id == StatesMeta.metadata_id, States.last_updated_ts == last))
                    .where(StatesMeta.entity_id.in_(entities[first : first + _CHUNK]))
                    .where(*said(States))
                )
                for entity_id, at, state in session.execute(before):
                    history[entity_id] = _join(Change(at, state, None), history.get(entity_id, []))
    return history


def _join(before: Change, changes: list[Change]) -> list[Change]:
    """Put the state from before the window in front, now that it is known what the first one changed."""
    if not changes:
        return [before]
    first, *rest = changes
    return [before, *([] if first.state == before.state else [Change(first.at, first.state, before.state)]), *rest]


def read_power(hass: Any, meters: list[str], start: float) -> dict[str, list[Slot]]:
    """Each power sensor's 5-minute statistics since `start`, in W."""
    from homeassistant.components.recorder.db_schema import StatisticsMeta, StatisticsShortTerm
    from homeassistant.const import UnitOfPower
    from homeassistant.helpers.recorder import session_scope
    from homeassistant.util.unit_conversion import PowerConverter
    from sqlalchemy import select

    power: dict[str, list[Slot]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for first in range(0, len(meters), _CHUNK):
            query = (
                select(
                    StatisticsMeta.statistic_id,
                    StatisticsMeta.unit_of_measurement,
                    StatisticsShortTerm.start_ts,
                    StatisticsShortTerm.min,
                    StatisticsShortTerm.max,
                    StatisticsShortTerm.mean,
                )
                .join(StatisticsMeta, StatisticsMeta.id == StatisticsShortTerm.metadata_id)
                .where(StatisticsMeta.statistic_id.in_(meters[first : first + _CHUNK]))
                .where(StatisticsShortTerm.start_ts >= start)
                .where(StatisticsShortTerm.min.is_not(None), StatisticsShortTerm.max.is_not(None))
                .order_by(StatisticsMeta.statistic_id, StatisticsShortTerm.start_ts)
            )
            for entity_id, unit, at, low, high, mean in session.execute(query):
                if unit not in PowerConverter.VALID_UNITS:
                    continue
                factor = PowerConverter.convert(1, unit, UnitOfPower.WATT)
                power.setdefault(entity_id, []).append(
                    Slot(at, low * factor, high * factor, None if mean is None else mean * factor)
                )
    return power


def rule_for(item: dict[str, Any]) -> dict[str, Any] | None:
    """The rule a suggestion comes with, as the editor fills it in for it. None for one that has none to offer.

    What goes off with a plug: the plug itself, or its power. A time of day is never taken over without
    somebody looking at it (a daily fault would get hidden), and the other kinds leave the rule to choose.
    And the second one of a device that is there twice, which goes by the rule of the first.
    """
    if item.get("kind") == "twin" and item.get("device"):
        return {CONF_RULE: RULE_FOLLOWS, CONF_FOLLOWED: item["device"]}
    if item.get("kind") == "plug" and item.get("entity"):
        return {CONF_RULE: RULE_PLUG_OFF, CONF_ENTITY: item["entity"]}
    if item.get("kind") == "power" and item.get("entity") and item.get("watts") is not None:
        return {
            CONF_RULE: RULE_PLUG_POWER,
            CONF_ENTITY: item["entity"],
            CONF_WATTS: item["watts"],
            CONF_MINUTES: DEFAULT_MINUTES,
        }
    return None
