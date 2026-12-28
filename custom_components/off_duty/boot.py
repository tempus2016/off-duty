"""How long a device takes to answer after its rule ends, and the boot delay that would fit.

Off Duty keeps the last few starts of each device. A start is one of two things:

- ready in time: the first try after the boot delay worked. How long the device really took is not known,
  only that it was no longer than the wait before that try (`measured` is False, `seconds` is that wait).
- measured: the first try failed, or the integration started while the device did not answer yet. Then
  `seconds` is the time from the end of the rule to the first entity that was available again. Home
  Assistant and Off Duty try again at set moments, so this is a little more than the device needed.

A start whose wait was cut short (its device answered on the network, or somebody woke it) and that did not work
at once is not kept: the tries came sooner, so when they worked says little about what the device needs.
Nor is one that was held up because other devices had to be back first, or because there is time between two
starts (start_order.py): that the device was ready after the longer wait says nothing about its boot delay. Only
when it was not ready even then is the time it needed kept, unless what it needed may have been the other device.

Nothing here changes a boot delay: `learned` says what to suggest, and `longer` what a rule that lets its boot
delay follow the starts (`boot_auto`) goes to. That is only ever a longer one. When every start is ready in time
nothing says how much less would also do, and trying it out would make starts fail, which would make it longer
again, and so on for ever. This way it stops by itself: a delay that covers the starts is not changed.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from statistics import median
from typing import Any

# How many starts are kept for each device.
KEEP = 8
# A longer boot delay is only suggested after this many starts that took longer than the delay.
MIN_MEASURED = 3
# The longest boot delay somebody can set. A start that took longer was not a device booting: somebody
# switched it on later, or it was broken.
LONGEST = 900
# The shortest a learned boot delay can be, and how often one changes at most.
SHORTEST = 5
CHANGE_EVERY = timedelta(days=1)
# An integration that started on the first try may write its states a moment later: still ready in time.
GRACE = 10
# How much is added to what the device usually needs.
HEADROOM = 1.25


def start(at: datetime, seconds: float, measured: bool) -> dict[str, Any]:
    """One start, as it is stored."""
    return {"at": at.isoformat(), "seconds": max(0, round(seconds)), "measured": measured}


def kept(starts: Any) -> list[dict[str, Any]]:
    """The last starts out of whatever the store has, without anything that is not a start."""
    found: list[dict[str, Any]] = []
    for item in starts if isinstance(starts, list) else []:
        if not isinstance(item, dict):
            continue
        seconds = item.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds <= LONGEST:
            continue
        found.append({"at": item.get("at"), "seconds": round(seconds), "measured": bool(item.get("measured"))})
    return found[-KEEP:]


def rounded(seconds: float) -> int:
    """Up to the next 10 s under 2 minutes, to the next 30 s from there on. Never more than the longest delay."""
    step = 10 if seconds <= 120 else 30
    return min(LONGEST, math.ceil(seconds / step) * step)


def suggested(measured: list[int]) -> int:
    """A boot delay for a device whose starts took this long: what it usually needs and a quarter more.

    Never less than the longest start: the measurements are already a little more than the device needed.
    """
    return rounded(max(median(measured) * HEADROOM, max(measured)))


def longer(starts: list[dict[str, Any]], delay: int) -> tuple[int, int] | None:
    """The longer boot delay for a rule that follows its starts, and what the device needed. None to stay at `delay`.

    As `learned` suggests one, from at least 3 starts that took longer than `delay`. But nobody looks at this one
    first, so one start that took far longer than the others (an update, a plug somebody forgot) does not decide:
    it is at most twice what the late starts usually took.
    """
    late = [s["seconds"] for s in starts if s["measured"] and s["seconds"] > delay]
    if len(late) < MIN_MEASURED:
        return None
    usual = median(late)
    wanted = max(SHORTEST, rounded(min(max(usual * HEADROOM, max(late)), usual * 2)))
    return (wanted, round(usual)) if wanted > delay else None


def learned(starts: list[dict[str, Any]], delay: int) -> dict[str, Any] | None:
    """What the last starts say about a boot delay of `delay` seconds, for the panel. None without starts.

    `suggest` is a longer delay, or None: only when at least 3 of the starts took longer than the delay.
    When every start was ready in time there is nothing to suggest: how much shorter would also work is
    not known. `failing` says that the last 3 starts all took longer.
    """
    if not starts:
        return None
    measured = [s["seconds"] for s in starts if s["measured"]]
    late = [seconds for seconds in measured if seconds > delay]
    found: dict[str, Any] = {
        "starts": [{"seconds": s["seconds"], "measured": s["measured"]} for s in starts],
        "delay": delay,
        "within": max(s["seconds"] for s in starts),
        "suggest": None,
        "failing": False,
    }
    if len(late) >= MIN_MEASURED:
        found |= {
            "suggest": suggested(measured),
            "about": round(median(measured)),
            "low": min(measured),
            "high": max(measured),
            "failing": all(s["measured"] and s["seconds"] > delay for s in starts[-MIN_MEASURED:]),
        }
    return found
