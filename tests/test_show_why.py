"""Show why: the chart of a suggestion and the numbers that say how sure it is."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from custom_components.off_duty.suggestions import (
    MAX_CHART_SPANS,
    SLOT_SECONDS,
    Candidate,
    Change,
    Habit,
    Slot,
    Span,
    chart,
    habit_spans,
    low_power,
    match_plug,
    match_times,
    suggest,
)

HOUR = 3600
DAY = 24 * HOUR
NOW = 100 * HOUR
ZONE = ZoneInfo("Europe/Amsterdam")


def _at(*when: int) -> float:
    return datetime(*when, tzinfo=ZONE).timestamp()


def _nights(count: int, delays: tuple[float, ...] = (10,)) -> tuple[list[Span], list[Span]]:
    """A plug that is off for 8 hours every day, and a device that follows it."""
    offs = [Span(i * DAY, i * DAY + 8 * HOUR) for i in range(count)]
    return offs, [Span(o.start + delays[i % len(delays)], (o.end or 0) + 30) for i, o in enumerate(offs)]


def _start(span: Span) -> float:
    return span.start


def _changes(some: list[Span], state: str, other: str) -> list[Change]:
    return [c for s in some for c in (Change(s.start, state, other), *([Change(s.end, other, state)] if s.end else []))]


# ---------------------------------------------------------------- how sure


def test_a_pair_knows_its_fastest_match_and_the_outages_without_the_plug() -> None:
    offs, down = _nights(4, delays=(12, 20, 15.4))
    pair = match_plug("switch.a", offs, down, NOW)
    assert pair
    assert (pair.low, pair.seconds, pair.others) == (12, 20, 0)
    # One long outage in the afternoon, with the plug on. A short one does not count, as in the matching.
    pair = match_plug(
        "switch.a", offs, sorted([*down, Span(12 * HOUR, 13 * HOUR), Span(14 * HOUR, 14 * HOUR + 60)], key=_start), NOW
    )
    assert pair
    assert (pair.matched, pair.total, pair.others) == (4, 4, 1)


def test_a_habit_knows_the_long_outages_at_other_times() -> None:
    nights = [Span(_at(2026, 6, day, 23), _at(2026, 6, day + 1, 7)) for day in range(1, 8)]
    habit = match_times(nights, _at(2026, 6, 8, 12), ZONE)
    assert habit
    assert habit.others == 0
    habit = match_times(
        sorted([*nights, Span(_at(2026, 6, 3, 10), _at(2026, 6, 3, 14))], key=_start), _at(2026, 6, 8, 12), ZONE
    )
    assert habit
    assert (habit.matched, habit.others) == (7, 1)


# ---------------------------------------------------------------- the chart


def test_the_chart_has_whole_seconds_cut_to_its_days() -> None:
    drawn = chart(1000.5, 5000.9, [Span(10, 1200.7), Span(2000.2, 2500.9), Span(4000, None)], [Span(900, 6000)])
    assert drawn == {
        "start": 1000,
        "end": 5000,
        "down": [[1000, 1200], [2000, 2500], [4000, None]],
        # One that lasts until now has no end, whether or not the record says when it ended.
        "against": [[1000, None]],
    }
    json.dumps(drawn)


def test_the_chart_leaves_out_what_is_outside_its_days_and_the_second_lane_when_there_is_none() -> None:
    assert chart(1000, 5000, [Span(10, 900), Span(5000, None)]) == {"start": 1000, "end": 5000, "down": []}
    assert chart(1000, 5000, [], []) == {"start": 1000, "end": 5000, "down": [], "against": []}


def test_a_chart_with_too_many_periods_begins_later() -> None:
    many = [Span(i * 100, i * 100 + 50) for i in range(MAX_CHART_SPANS + 25)]
    few = [Span(0, 40), Span(2600, 2700), Span(9000, 9100)]
    drawn = chart(0, 100_000, many, few)
    assert len(drawn["down"]) == MAX_CHART_SPANS
    assert drawn["start"] == drawn["down"][0][0] == 2500
    # The other lane is cut at the same moment, so nothing is drawn against a lane that is not there.
    assert drawn["against"] == [[2600, 2700], [9000, 9100]]
    drawn = chart(0, 100_000, few, many)
    assert len(drawn["against"]) == MAX_CHART_SPANS
    assert drawn["down"] == [[2600, 2700], [9000, 9100]]


def test_power_under_the_limit_becomes_periods() -> None:
    slots = [
        Slot(i * SLOT_SECONDS, low, high) for i, (low, high) in enumerate([(1, 2), (1, 2), (1, 60), (50, 60), (1, 2)])
    ]
    # A slot that is missing ends the period: nothing is known about it.
    slots.append(Slot(7 * SLOT_SECONDS, 1, 2))
    assert low_power(slots, 5) == [Span(0, 600), Span(1200, 1500), Span(2100, 2400)]
    assert low_power(slots, 1) == []


def test_the_hours_of_a_habit_on_each_of_its_days() -> None:
    every = Habit("23:00", "07:00", None, 7, 7)
    found = habit_spans(every, _at(2026, 6, 1, 12), _at(2026, 6, 4, 2), ZONE)
    # The night that is going on counts, and so would one that was going on at the start.
    assert found == [Span(_at(2026, 6, day, 23), _at(2026, 6, day + 1, 7)) for day in (1, 2, 3)]
    assert habit_spans(every, _at(2026, 6, 1, 3), _at(2026, 6, 1, 12), ZONE)[0].start == _at(2026, 5, 31, 23)
    # 1 June 2026 is a Monday.
    weekend = Habit("09:00", "17:30", ["sat", "sun"], 4, 4)
    found = habit_spans(weekend, _at(2026, 6, 1), _at(2026, 6, 9), ZONE)
    assert found == [Span(_at(2026, 6, day, 9), _at(2026, 6, day, 17, 30)) for day in (6, 7)]


def test_the_hours_of_a_habit_follow_the_clock_when_it_changes() -> None:
    # The clocks go back on 25 October 2026: that night is an hour longer.
    [night] = habit_spans(Habit("23:00", "07:00", None, 7, 7), _at(2026, 10, 24, 12), _at(2026, 10, 25, 12), ZONE)
    assert night.end and night.end - night.start == 9 * HOUR


# ---------------------------------------------------------------- in the suggestions


def test_a_plug_suggestion_shows_the_outages_against_the_plug() -> None:
    offs, down = _nights(4, delays=(12, 20))
    history = {
        "sensor.tv": [Change(-DAY, "on", None), *_changes(down, "unavailable", "on")],
        "switch.plug": [Change(-DAY, "on", None), *_changes(offs, "off", "on")],
    }
    device = Candidate("tv", {"sensor.tv": None}, frozenset({"switch.plug"}), True)
    [item] = suggest([device], history, NOW, 5)
    assert (item["kind"], item["matched"], item["total"], item["low"], item["seconds"], item["others"]) == (
        "plug",
        4,
        4,
        12,
        20,
        0,
    )
    assert item["chart"] == {
        "start": NOW - 5 * DAY,
        "end": NOW,
        "down": [[int(d.start), int(d.end or 0)] for d in down],
        "against": [[int(o.start), int(o.end or 0)] for o in offs],
    }


def test_the_chart_begins_where_the_record_does() -> None:
    offs, down = _nights(4)
    history = {
        "sensor.tv": _changes(down, "unavailable", "on"),
        "switch.plug": _changes(offs, "off", "on"),
    }
    device = Candidate("tv", {"sensor.tv": None}, frozenset({"switch.plug"}), True)
    [item] = suggest([device], history, NOW, 14)
    # 14 days were asked for, and the first thing on record is the first outage.
    assert item["chart"]["start"] == int(down[0].start)


def test_a_power_suggestion_shows_when_the_power_was_low() -> None:
    _offs, down = _nights(4)
    slots = [
        Slot(float(at), *((0.5, 1.0) if any(d.start - 300 <= at < (d.end or 0) for d in down) else (40.0, 80.0)))
        for at in range(-DAY, NOW, SLOT_SECONDS)
    ]
    history = {"sensor.tv": [Change(-DAY, "on", None), *_changes(down, "unavailable", "on")]}
    device = Candidate("tv", {"sensor.tv": None}, frozenset(), True, frozenset({"sensor.plug_power"}))
    [item] = suggest([device], history, NOW, 5, {"sensor.plug_power": slots})
    assert item["kind"] == "power"
    assert len(item["chart"]["against"]) == len(item["chart"]["down"]) == 4
    assert item["chart"]["against"][0] == [0, 8 * HOUR + 300]


def test_a_times_suggestion_shows_the_outages_against_its_hours() -> None:
    nights = [Span(_at(2026, 6, day, 22, 50), _at(2026, 6, day + 1, 6, 55)) for day in range(1, 8)]
    now = _at(2026, 6, 8, 12)
    history = {"light.desk": [Change(_at(2026, 5, 20), "on", None), *_changes(nights, "unavailable", "on")]}
    [item] = suggest([Candidate("desk", {"light.desk": None}, frozenset(), True)], history, now, 10, tz=ZONE)
    assert (item["kind"], item["start"], item["end"], item["others"]) == ("times", "22:50", "06:55", 0)
    assert item["chart"]["down"] == [[int(n.start), int(n.end or 0)] for n in nights]
    # Every night of the 10 days, also the ones from before the device began to go offline.
    assert item["chart"]["against"][0] == [int(_at(2026, 5, 29, 22, 50)), int(_at(2026, 5, 30, 6, 55))]
    assert item["chart"]["against"][-1] == [int(_at(2026, 6, 7, 22, 50)), int(_at(2026, 6, 8, 6, 55))]
    assert len(item["chart"]["against"]) == 10


def test_a_device_that_is_mostly_offline_shows_one_lane() -> None:
    now = 20.0 * DAY
    gone = Candidate("tv", {"switch.tv": 16.0 * DAY}, frozenset(), True)
    [item] = suggest([gone], {"switch.tv": [Change(DAY, "on", None), Change(16.0 * DAY, "unavailable", "on")]}, now, 14)
    assert item["kind"] == "offline"
    assert item["chart"] == {"start": 13 * DAY, "end": 20 * DAY, "down": [[16 * DAY, None]]}


def test_a_device_to_watch_has_no_chart() -> None:
    device = Candidate("dev", {"binary_sensor.smoke": None}, frozenset(), True, watch="smoke")
    [item] = suggest([device], {"binary_sensor.smoke": [Change(DAY, "off", None)]}, 20.0 * DAY, 10)
    assert item["kind"] == "watch"
    assert "chart" not in item
