"""A rule nobody has needed for a long time, so that old rules do not pile up.

Off Duty keeps for each device when its rule last had it off duty (`used_at`), and since when it has the
rule it has now (`rule_since`: when the rule was made, or when its conditions last changed). A rule that has
not been used for 60 days is pointed out in the overview, once, as something to look at. Nothing here
removes a rule.

What does not count:

- Off duty by hand or for a holiday: that says nothing about the rule.
- The time Off Duty was paused: the rule could not be used then.
- A rule with dates in it is for a season, and may rest for most of a year by design: it gets a full year.
- A rule that is used by choice (by hand, the switch), one on trial (the trial has its own verdict), a
  device that must stay on, and a device whose rule is the one of a label or a room (it is not its own to
  remove) are never pointed out.

An Off Duty from before this kept no such times. For a rule from then, `rule_since` is the moment of the
update (`known` is False: the rule is older than that), so nothing is pointed out for 60 days after it.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .const import CONF_RULE, RULE_DATES, RULE_MANUAL, RULE_MUST_STAY_ON, RULE_PLUG_OFF, RULE_SWITCH
from .rules import conditions, everything
from .trial import on_trial

# A rule that was not used for this many days is pointed out.
UNUSED_DAYS = 60
# And one with dates in it after this many: its season comes round once a year.
DATES_DAYS = 365
# While a device is off duty by its rule, "last used" is written again this often.
NOTE_EVERY = timedelta(days=1)


def judged(rule: dict) -> bool:
    """True for a rule that is there to be used by itself, so one that can go unused."""
    kinds = {condition.get(CONF_RULE) for condition in conditions(rule)}
    return not kinds & {RULE_MANUAL, RULE_SWITCH, RULE_MUST_STAY_ON} and not on_trial(rule)


def days_needed(rule: dict) -> int:
    """How many days without use it takes before this rule is pointed out."""
    # Also when the dates are an exception: it may have been that all the time.
    seasonal = any(condition.get(CONF_RULE) == RULE_DATES for condition in everything(rule))
    return DATES_DAYS if seasonal else UNUSED_DAYS


def only_plug(rule: dict) -> dict | None:
    """The one condition of a rule that is nothing but "its plug is off", without exceptions, or None."""
    found = everything(rule)
    return found[0] if len(found) == 1 and found[0].get(CONF_RULE) == RULE_PLUG_OFF else None


def pause_part(paused_since: datetime | None, start: datetime, now: datetime) -> float:
    """The seconds of the pause that is going on now that fall after `start`."""
    if paused_since is None:
        return 0.0
    return max(0.0, (now - max(paused_since, start)).total_seconds())


def idle(start: datetime, now: datetime, paused: float) -> timedelta:
    """How long a rule went unused since `start`, leaving out the seconds Off Duty was paused."""
    return now - start - timedelta(seconds=max(0.0, paused))
