"""The pure rule checks."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.off_duty.rules import (
    PowerTrack,
    all_unavailable,
    any_seen,
    combine,
    conditions,
    in_date_range,
    in_time_window,
    parse_clock,
    parse_month_day,
    power_low,
    rule_says_off,
)


def test_parse_month_day() -> None:
    assert parse_month_day("03-31") == (3, 31)
    assert parse_month_day(" 02-29 ") == (2, 29)
    for bad in ("3-31", "02-30", "13-01", "31/03", ""):
        with pytest.raises(ValueError):
            parse_month_day(bad)


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 11, 1), True),
        (date(2026, 12, 25), True),
        (date(2027, 1, 1), True),
        (date(2027, 3, 31), True),
        (date(2027, 4, 1), False),
        (date(2026, 10, 31), False),
    ],
)
def test_date_range_wraps_over_new_year(today: date, expected: bool) -> None:
    assert in_date_range(today, "11-01", "03-31") is expected


def test_date_range_inside_one_year() -> None:
    assert in_date_range(date(2026, 6, 15), "06-01", "06-30")
    assert not in_date_range(date(2026, 7, 1), "06-01", "06-30")


def test_power_low_needs_the_full_wait() -> None:
    track = PowerTrack()
    t0 = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)
    assert not power_low(1.0, 3, 2, track, t0)
    assert not power_low(1.2, 3, 2, track, t0 + timedelta(seconds=90))
    assert power_low(1.1, 3, 2, track, t0 + timedelta(minutes=2))
    # Back above the threshold resets the wait.
    assert not power_low(50, 3, 2, track, t0 + timedelta(minutes=3))
    assert track.below_since is None


def test_power_low_ignores_an_unavailable_plug() -> None:
    track = PowerTrack()
    t0 = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)
    assert not power_low(None, 3, 2, track, t0)
    assert track.below_since is None


def test_rule_reasons() -> None:
    now = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)
    common = {"sun_state": "above_horizon", "switch_on": False, "local": now, "now": now, "track": PowerTrack()}
    assert rule_says_off({"rule": "plug_off", "entity": "switch.p"}, entity_state="off", **common) == (
        True,
        "Its plug is off (switch.p)",
    )
    assert rule_says_off({"rule": "plug_off", "entity": "switch.p"}, entity_state="unavailable", **common)[0] is False
    assert rule_says_off({"rule": "sun_down"}, entity_state=None, **{**common, "sun_state": "below_horizon"})[0]
    assert rule_says_off({"rule": "switch"}, entity_state=None, **{**common, "switch_on": True})[0]
    assert rule_says_off({"rule": "manual"}, entity_state=None, **common)[0] is False
    assert rule_says_off({"rule": "must_stay_on"}, entity_state=None, **common)[0] is False


OFFICE = {
    "rule": "times",
    "start": "08:00",
    "end": "17:00",
    "days": ["mon", "tue", "wed", "thu", "fri"],
    "on_duty": True,
}
NIGHT_SHIFT = {"rule": "times", "start": "22:00", "end": "06:00", "days": ["fri"], "on_duty": True}


@pytest.mark.parametrize(
    ("rule", "at", "off"),
    [
        # 5 June 2026 is a Friday.
        (OFFICE, "2026-06-05T07:59", True),
        (OFFICE, "2026-06-05T08:00", False),
        (OFFICE, "2026-06-05T16:59", False),
        (OFFICE, "2026-06-05T17:00", True),
        # The whole of a day that is not chosen is off duty.
        (OFFICE, "2026-06-06T12:00", True),
        (OFFICE, "2026-06-07T23:59", True),
        (OFFICE, "2026-06-08T08:00", False),
        # Hours that run past midnight belong to the day they start on.
        (NIGHT_SHIFT, "2026-06-05T21:59", True),
        (NIGHT_SHIFT, "2026-06-05T22:00", False),
        (NIGHT_SHIFT, "2026-06-06T05:59", False),
        (NIGHT_SHIFT, "2026-06-06T06:00", True),
        (NIGHT_SHIFT, "2026-06-05T05:00", True),
        (NIGHT_SHIFT, "2026-06-06T23:00", True),
        # Every day, and equal times: on duty all week, so never off duty.
        ({"rule": "times", "start": "08:00", "end": "17:00", "on_duty": True}, "2026-06-06T12:00", False),
        ({"rule": "times", "start": "08:00", "end": "17:00", "on_duty": True}, "2026-06-06T18:00", True),
        ({"rule": "times", "start": "06:00", "end": "06:00", "on_duty": True}, "2026-06-06T05:59", False),
        # Without the key, or with it off, the times are the off duty ones as before.
        ({"rule": "times", "start": "08:00", "end": "17:00", "on_duty": False}, "2026-06-06T12:00", True),
        ({"rule": "times", "start": "08:00", "end": "17:00"}, "2026-06-06T18:00", False),
    ],
)
def test_on_duty_hours(rule: dict, at: str, off: bool) -> None:
    local = datetime.fromisoformat(at)
    verdict = rule_says_off(
        rule, entity_state=None, sun_state=None, switch_on=False, local=local, now=local, track=PowerTrack()
    )
    reason = f"{'Outside' if rule.get('on_duty') else 'Between'} {rule['start']} {'to' if rule.get('on_duty') else 'and'} {rule['end']}"
    assert verdict == ((True, reason) if off else (False, ""))


def test_on_duty_hours_as_a_second_condition() -> None:
    rule = {"rule": "plug_off", "entity": "switch.p", "join": "and", "second": OFFICE}
    saturday = datetime.fromisoformat("2026-06-06T12:00")
    answers = [
        rule_says_off(
            condition,
            entity_state="off",
            sun_state=None,
            switch_on=False,
            local=saturday,
            now=saturday,
            track=PowerTrack(),
        )
        for condition in conditions(rule)
    ]
    assert combine(rule, answers) == (True, "Its plug is off (switch.p) and outside 08:00 to 17:00")


def test_seen_and_unavailable() -> None:
    assert all_unavailable(["unavailable", None])
    assert not all_unavailable(["unavailable", "unknown"])
    assert not all_unavailable([])
    assert any_seen(["unavailable", "12"])
    assert not any_seen(["unavailable", "unknown"])


def test_two_conditions() -> None:
    dates = {"rule": "dates", "start": "11-01", "end": "03-31"}
    either = {"rule": "plug_off", "entity": "switch.p", "join": "or", "second": dates}
    both = {**either, "join": "and"}
    # Each one with only its own settings: the first is not the rule with the second in it.
    assert conditions(either) == [{"rule": "plug_off", "entity": "switch.p"}, dates]
    assert conditions(dates) == [dates]
    plug, season, no = (True, "Its plug is off (switch.p)"), (True, "Between 11-01 and 03-31"), (False, "")
    assert combine(either, [no, no]) == no
    assert combine(either, [no, season]) == season
    assert combine(either, [plug, season]) == plug
    assert combine(both, [plug, no]) == no
    assert combine(both, [plug, season]) == (True, "Its plug is off (switch.p) and between 11-01 and 03-31")
    assert combine(dates, [season]) == season


def test_parse_clock() -> None:
    assert parse_clock("23:05").hour == 23
    assert parse_clock("07:30:00").minute == 30
    for bad in ("7:30", "24:00", "12:60", "noon", ""):
        with pytest.raises(ValueError):
            parse_clock(bad)


@pytest.mark.parametrize(
    ("at", "start", "end", "days", "expected"),
    [
        ("2026-06-05T12:59", "13:00", "14:00", None, False),
        ("2026-06-05T13:00", "13:00", "14:00", None, True),
        ("2026-06-05T14:00", "13:00", "14:00", None, False),
        ("2026-06-05T23:30", "23:00", "07:00", None, True),
        ("2026-06-06T06:59", "23:00", "07:00", None, True),
        ("2026-06-06T07:00", "23:00", "07:00", None, False),
        # 5 June 2026 is a Friday, and its night ends on Saturday.
        ("2026-06-05T23:30", "23:00", "07:00", ["fri"], True),
        ("2026-06-06T06:00", "23:00", "07:00", ["fri"], True),
        ("2026-06-05T06:00", "23:00", "07:00", ["fri"], False),
        ("2026-06-06T23:30", "23:00", "07:00", ["fri"], False),
        # Monday looks back at Sunday.
        ("2026-06-08T06:00", "23:00", "07:00", ["sun"], True),
        # Equal times are the whole day.
        ("2026-06-06T00:00", "00:00", "00:00", ["sat"], True),
        ("2026-06-06T23:59", "00:00", "00:00", ["sat"], True),
        ("2026-06-07T00:00", "00:00", "00:00", ["sat"], False),
    ],
)
def test_time_window(at: str, start: str, end: str, days: list[str] | None, expected: bool) -> None:
    assert in_time_window(datetime.fromisoformat(at), start, end, days) is expected
