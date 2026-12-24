"""A rule on trial: what it would have done, and whether the device was really off at those times.

A rule with `trial_until` is worked out as any other, but nothing is done for it: its device stays on duty
and its integration stays loaded. Off Duty only notes each period in which the device would have been off
duty. Because the integration keeps running, the device itself says whether the rule was right: a device
that is off shows as unavailable (or its integration cannot start, which gives the same), one that is in
use stays available.

For each period Off Duty adds up how long it looked, and for how much of that time every entity of the
device was unavailable. A period counts as "really off" when that was half of the time or more, and as
"not off" when it was less: one such period is enough to say that the rule does not fit. A device without
entities cannot be judged, and neither can the time Home Assistant was not running: such a period counts,
without a verdict.

The trial does not end by itself. After `trial_until` nothing more is noted, and the rule still unloads
nothing until somebody makes it real.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .const import CONF_RULE, CONF_TRIAL_UNTIL, RULE_MANUAL, RULE_MUST_STAY_ON, RULE_SWITCH

# How many periods are kept for the rule editor. The counts are of all of them.
KEEP = 5
# Unavailable for this share of a period or more: the device was really off.
REALLY_OFF = 0.5


def on_trial(rule: dict) -> bool:
    """True for a rule that unloads nothing yet. Never for what somebody does on purpose, or must stay on."""
    return CONF_TRIAL_UNTIL in rule and rule.get(CONF_RULE) not in (RULE_SWITCH, RULE_MANUAL, RULE_MUST_STAY_ON)


def until_of(rule: dict) -> datetime | None:
    """When the trial of the rule ends, or None when that cannot be read: then it is over."""
    try:
        found = dt_util.parse_datetime(str(rule.get(CONF_TRIAL_UNTIL)))
    except (TypeError, ValueError):
        return None
    return dt_util.as_utc(found) if found and found.tzinfo else None


def is_over(rule: dict, now: datetime) -> bool:
    until = until_of(rule)
    return until is None or now >= until


@dataclass
class Trial:
    """What a rule on trial would have done so far, for one device."""

    count: int = 0
    seconds: float = 0.0
    # Of the periods that could be judged: how many times the device was really off, and how many times not.
    real: int = 0
    unfit: int = 0
    periods: list[dict[str, Any]] = field(default_factory=list)
    # The trial time ended, and the log says so.
    over: bool = False
    # The period that is going on: since when, why, and what was seen of the device in it.
    start: datetime | None = None
    reason: str = ""
    looked: float = 0.0
    gone: float = 0.0
    last: datetime | None = None
    was_gone: bool = False

    def begin(self, now: datetime, reason: str) -> None:
        self.start, self.reason = now, reason
        self.looked, self.gone, self.last, self.was_gone = 0.0, 0.0, None, False

    def look(self, now: datetime, gone: bool | None) -> None:
        """Add the time since the last look. `gone` is None while nothing can be said about the device."""
        if self.start is None:
            return
        if self.last is not None and gone is not None:
            seconds = max(0.0, (now - self.last).total_seconds())
            self.looked += seconds
            if self.was_gone:
                self.gone += seconds
        self.last = None if gone is None else now
        self.was_gone = bool(gone)

    def end(self, now: datetime) -> dict[str, Any] | None:
        """Close the period that is going on, and return it as it is kept."""
        if self.start is None:
            return None
        share = round(self.gone / self.looked, 2) if self.looked > 0 else None
        period = {"start": self.start.isoformat(), "end": now.isoformat(), "off": share, "reason": self.reason}
        self.count += 1
        self.seconds += max(0.0, (now - self.start).total_seconds())
        if share is not None:
            if share >= REALLY_OFF:
                self.real += 1
            else:
                self.unfit += 1
        self.periods = [*self.periods, period][-KEEP:]
        self.begin(now, "")
        self.start = None
        return period

    def saved(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "seconds": round(self.seconds),
            "real": self.real,
            "unfit": self.unfit,
            "periods": self.periods,
            "over": self.over,
            "start": self.start.isoformat() if self.start else None,
            "reason": self.reason,
            "looked": round(self.looked, 1),
            "gone": round(self.gone, 1),
            "last": self.last.isoformat() if self.last else None,
            "was_gone": self.was_gone,
        }

    @classmethod
    def restored(cls, saved: Any, reloading: bool) -> Trial:
        """Carry on from what `saved` returned. Whatever else the store has gives an empty record."""
        if not isinstance(saved, dict):
            return cls()
        try:
            trial = cls(
                count=max(0, int(saved.get("count") or 0)),
                seconds=max(0.0, float(saved.get("seconds") or 0)),
                real=max(0, int(saved.get("real") or 0)),
                unfit=max(0, int(saved.get("unfit") or 0)),
                periods=[p for p in saved.get("periods") or [] if isinstance(p, dict)][-KEEP:],
                over=bool(saved.get("over")),
                start=_parse(saved.get("start")),
                reason=str(saved.get("reason") or ""),
                looked=max(0.0, float(saved.get("looked") or 0)),
                gone=max(0.0, float(saved.get("gone") or 0)),
                was_gone=bool(saved.get("was_gone")),
            )
        except (TypeError, ValueError):
            return cls()
        # What the device did while Home Assistant was not running is not known.
        trial.last = _parse(saved.get("last")) if reloading and trial.start else None
        return trial

    def shown(self, rule: dict, now: datetime) -> dict[str, Any]:
        """What the panel shows of it."""
        until = until_of(rule)
        return {
            "until": until.isoformat() if until else None,
            "over": until is None or now >= until,
            "count": self.count,
            "seconds": round(self.seconds),
            "real": self.real,
            "unfit": self.unfit,
            "periods": self.periods,
            "since": self.start.isoformat() if self.start else None,
        }


def _parse(value: Any) -> datetime | None:
    try:
        return dt_util.parse_datetime(value) if value else None
    except (TypeError, ValueError):
        return None
