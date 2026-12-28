"""The test alerts that were sent: where to, when, and whether somebody pressed a button under one.

A notifier only says that it took a message, never that a phone showed it. So "sent" is all Off Duty knows, until
somebody presses a button of the test: that can only be done where it arrived.

Kept in `hass.data`, because a test is sent before the place is saved, and saving reloads Off Duty. Not in the
store: a restart forgets them. Nothing of a test is in the log, counted or held back by Do not disturb.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

_DATA = f"{DOMAIN}_samples"
# The least time between two tests to one place, and how long the panel tells about one.
EVERY = timedelta(seconds=10)
KEEP = timedelta(hours=24)


@dataclass
class Sample:
    """The last test that went to one place."""

    at: datetime
    # The notifier took it. Until then it is only being tried.
    sent: bool = False
    # Whether there were buttons under it, and how many seconds later one was pressed.
    buttons: bool = False
    seen_after: float | None = None


@callback
def samples(hass: HomeAssistant) -> dict[str, Sample]:
    """The last test of each place."""
    return hass.data.setdefault(_DATA, {})


@callback
def begin(hass: HomeAssistant, places: list[str], now: datetime) -> bool:
    """Note that a test goes to these places. False, and nothing is noted, when one of them just had one."""
    known = samples(hass)
    for place in [place for place, sample in known.items() if now - sample.at >= KEEP]:
        del known[place]
    # A clock that was set back must not keep a place waiting.
    if any(place in known and timedelta(0) <= now - known[place].at < EVERY for place in places):
        return False
    known.update({place: Sample(now) for place in places})
    return True


@callback
def shown(hass: HomeAssistant, now: datetime) -> dict[str, dict[str, Any]]:
    """What the panel tells about them, by place."""
    return {
        place: {"at": sample.at.isoformat(), "buttons": sample.buttons, "seen_after": sample.seen_after}
        for place, sample in samples(hass).items()
        if (sample.sent or sample.seen_after is not None) and now - sample.at < KEEP
    }
