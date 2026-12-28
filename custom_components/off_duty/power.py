"""One message after a power cut: when it was, how many devices are there again, and which are not.

Home Assistant cannot see a power cut: it was off itself. So this says "probably", and only when three things
are so:

- Home Assistant did not stop in an orderly way. The store says whether it did (`clean`): that is written as the
  first thing of a stop, when Off Duty is reloaded or turned off, and into the copy a backup gets. A store without
  it, from an older Off Duty, says nothing, and then nothing is told;
- the machine itself was started again. Linux has another boot id then. A container that was killed, or a Home
  Assistant that crashed, runs on the same one. Where there is no such id this is left out;
- `LOOK_SECONDS` after the start, at least `MIN_GONE` of the watched devices that should be there are gone, or a
  third of them and two at least. Not one that was gone before.

When it was is only known as "between": after the last sign of life, and before Home Assistant was there again.
The last sign of life is the newest state the recorder has from before the start, or the last time the store was
written when that is later. Nothing is written for it while Home Assistant runs.

The message goes out `READY_SECONDS` after the start. That is before the alerts about missing devices come with the
usual 5 minutes, so nothing waits for it: whoever is named in it is told sooner than without it. A device that must
stay on and is named gets no first message of its own for `TOLD` after that. Its Repairs issue, its event, its log
line, the repeats and the message that it is back are as ever.

There is one of these for each run of Home Assistant, in `hass.data`: a reload of Off Duty in the minutes after the
start must not lose it.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .causes import is_gone
from .const import CONF_CAN_WAIT, DOMAIN
from .devices import telling_entities
from .escalation import Step

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

LOOK_SECONDS = 30
# Under the 5 minutes of the usual alert by more than two passes: the message is always first.
READY_SECONDS = 255
MIN_GONE = 3
# For so long the message stands for the first alert of a device it names. After that it is no longer the same news.
TOLD = timedelta(hours=1)
# How long to wait for more devices that come back, before that is told.
TOGETHER = timedelta(minutes=1)
# Longer than this and it is more likely an old copy of the machine that was put back.
LONGEST = timedelta(days=7)
_BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


def boot_id() -> str:
    """Something that is another one after each start of the machine, or "" where nobody can tell. Reads a file."""
    try:
        return sha256(_BOOT_ID.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _parse(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def _ids(value: Any) -> set[str]:
    return {one for one in value if isinstance(one, str)} if isinstance(value, list) else set()


@dataclass
class Cut:
    """What may have been a power cut, until it is told or turned out to be none."""

    # The last sign of life before it, and by when Home Assistant was there again (None: not worked out yet).
    began: datetime
    until: datetime | None = None
    # Enough devices were gone after the start.
    proven: bool = False
    # The devices that did not come back, once that was looked at, and how many should be there.
    away: set[str] | None = None
    total: int = 0
    # It waits for the end of Do not disturb, and the log says so.
    held: bool = False
    # The recorder can still say more about `began`: only of the start right after it.
    fresh: bool = False

    def saved(self) -> dict[str, Any]:
        return {
            "began": self.began.isoformat(),
            "until": self.until.isoformat() if self.until else None,
            "proven": self.proven,
            "away": sorted(self.away) if self.away is not None else None,
            "total": self.total,
            "held": self.held,
        }

    @classmethod
    def restored(cls, saved: Any) -> Cut | None:
        if not isinstance(saved, dict) or (began := _parse(saved.get("began"))) is None:
            return None
        total = saved.get("total")
        return cls(
            began,
            _parse(saved.get("until")),
            saved.get("proven") is True,
            _ids(saved["away"]) if isinstance(saved.get("away"), list) else None,
            total if isinstance(total, int) else 0,
            saved.get("held") is True,
        )

    @property
    def known(self) -> bool:
        """Whether the two moments can be told. Not when the clock of the machine was wrong."""
        return self.until is not None and self.until > self.began


@dataclass
class Told:
    """The devices that must stay on and were named in the message."""

    at: datetime
    devices: set[str]
    # Those that have no alert of their own yet, and those of them that came back before they got one.
    quiet: set[str] = field(default_factory=set)
    back: set[str] = field(default_factory=set)
    back_at: datetime | None = None
    # Whether the message was sent on, because nobody reacted, and the devices it named then. See escalation.py.
    step: Step = field(default_factory=Step)
    named: set[str] = field(default_factory=set)

    def saved(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat(),
            "devices": sorted(self.devices),
            "quiet": sorted(self.quiet),
            "back": sorted(self.back),
            "back_at": self.back_at.isoformat() if self.back_at else None,
            **({"step": self.step.saved(), "named": sorted(self.named)} if self.step != Step() else {}),
        }

    @classmethod
    def restored(cls, saved: Any) -> Told | None:
        if not isinstance(saved, dict) or (at := _parse(saved.get("at"))) is None:
            return None
        lists = (_ids(saved.get(key)) for key in ("devices", "quiet", "back"))
        return cls(
            at,
            *lists,
            back_at=_parse(saved.get("back_at")),
            step=Step.restored(saved.get("step")) or Step(),
            named=_ids(saved.get("named")),
        )


class Power:
    """Finds out whether there was a power cut before this run of Home Assistant, and tells once."""

    def __init__(self, hass: HomeAssistant, boot: str) -> None:
        self.hass = hass
        self.boot = boot
        self.cut: Cut | None = None
        self.told: Told | None = None
        # The watched devices that were gone when that was last written, for the next start.
        self.gone: set[str] = set()
        # Nobody has to wonder about an end from here on: Home Assistant stops, or Off Duty does.
        self.leaving = False
        # A backup is being made: what is put back from it one day was no power cut.
        self.backing_up = False
        # By a clock that nobody sets: the one of the machine can be wrong until it asked for the time.
        self._begun = time.monotonic()
        self._started: float | None = None
        self._looked = False

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """What the run of Home Assistant before this one left. A store from before this has nothing."""
        if not isinstance(saved, dict):
            return
        self.gone = _ids(saved.get("gone"))
        self.told = Told.restored(saved.get("told"))
        cut = Cut.restored(saved.get("cut"))
        at, boot = _parse(saved.get("at")), saved.get("boot")
        same_machine_run = bool(boot and self.boot and boot == self.boot)
        if at is not None and saved.get("clean") is False and not same_machine_run:
            # With one that was not told yet it is one story: the lights went on and off again.
            self.cut = Cut(cut.began, proven=cut.proven) if cut else Cut(at, fresh=True)
        elif cut and cut.proven:
            self.cut = cut

    def saved(self, manager: OffDutyManager) -> dict[str, Any]:
        if self._seconds_in >= READY_SECONDS and not (self.leaving or (self.cut and self.cut.away is None)):
            # Not while devices are still on their way after a start: that says nothing about them.
            self.gone = {d for d in manager.devices if is_gone(self.hass, d)}
        return {
            "at": dt_util.utcnow().isoformat(),
            "clean": self.leaving or self.backing_up,
            "boot": self.boot,
            "gone": sorted(self.gone),
            **({"cut": self.cut.saved()} if self.cut else {}),
            **({"told": self.told.saved()} if self.told else {}),
        }

    # ------------------------------------------------------------------ what happened

    @callback
    def started(self) -> None:
        """Home Assistant has started: from here on the devices get their time. A reload of Off Duty is no start."""
        if self._started is None:
            self._started = time.monotonic()

    @property
    def _seconds_in(self) -> float:
        """How many seconds ago Home Assistant started. 0 before that."""
        return time.monotonic() - self._started if self._started is not None else 0

    def _should_be(self, state: DeviceState) -> bool:
        """Whether this device should be there now."""
        if not telling_entities(self.hass, state.device_id):
            return False
        if state.must_stay_on:
            return not state.maintenance
        # Off by its rule, by hand or by a planned time, also when only its name does not say so (a wait, a trial,
        # a pause), or still coming back: nobody misses it.
        quiet = state.off_duty or state.paused_off or state.waiting_until or state.trial.start
        return not (quiet or state.expected_since or state.not_back)

    def _expected(self, manager: OffDutyManager) -> dict[str, DeviceState]:
        """The watched devices that should be there now, and were not gone before."""
        return {d: state for d, state in manager.devices.items() if d not in self.gone and self._should_be(state)}

    @callback
    def look(self, manager: OffDutyManager, now: datetime) -> bool:
        """Look whether there is something to tell, and tell it. Returns True when something changed."""
        if not manager.power_report:
            changed = bool(self.cut or self.told)
            self.cut = self.told = None
            return changed
        changed = self._follow(manager, now)
        if self.cut is None:
            return changed
        if not self._looked and self._seconds_in >= LOOK_SECONDS:
            self._looked = changed = True
            expected = self._expected(manager)
            # One whose alert was open before is not new either.
            gone = sum(is_gone(self.hass, d) and not (s.missing or s.switched_off) for d, s in expected.items())
            self.cut.proven |= gone >= MIN_GONE or (gone >= 2 and gone * 3 >= len(expected))
            if not self.cut.proven:
                _LOGGER.debug("No power cut: %s of %s devices were gone", gone, len(expected))
                self.cut = None
                return True
            if self.cut.fresh:
                self.hass.async_create_task(self._ask_recorder(self.cut), "off_duty last sign of life")
        if self._seconds_in < READY_SECONDS:
            return changed
        if self.cut.away is None:
            self._decide(manager, self.cut)
            changed = True
        return self._tell(manager, now) or changed

    async def _ask_recorder(self, cut: Cut) -> None:
        """The recorder writes every few seconds, so it knows better when the last sign of life was."""
        if "recorder" not in self.hass.config.components:
            return
        from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

        try:
            last = await get_instance(self.hass).async_add_executor_job(_last_state, self.hass)
        except Exception as err:  # noqa: BLE001 - whatever the database raises, the store knows a moment too
            _LOGGER.debug("The recorder could not say when Home Assistant was last there: %s", err)
            return
        if last and last > cut.began:
            cut.began = last

    def _decide(self, manager: OffDutyManager, cut: Cut) -> None:
        """Everything had its time to start: who is there, and who is not."""
        cut.until = dt_util.utcnow() - timedelta(seconds=time.monotonic() - self._begun)
        if cut.until - cut.began > LONGEST:
            _LOGGER.debug("Not told: the last sign of life is from %s", cut.began)
            self.cut = None
            return
        expected = self._expected(manager)
        cut.total = len(expected)
        cut.away = {device_id for device_id in expected if is_gone(self.hass, device_id)}
        reason = f"Devices not back: {len(cut.away)}"
        if between := self.between(cut):
            reason = f"Between {between[0]} and {between[1]}, devices not back: {len(cut.away)}"
        manager.log_summary("power_cut", reason)

    @staticmethod
    def between(cut: Cut) -> tuple[str, str] | None:
        """The two moments as text, or None when they are not known. With the day when it is not today."""
        if not cut.known:
            return None
        today = dt_util.now().date()

        def said(moment: datetime) -> str:
            local = dt_util.as_local(moment)
            return local.strftime("%H:%M" if local.date() == today else "%Y-%m-%d %H:%M")

        # Up to the next whole minute: it must not be over sooner than is known.
        return said(cut.began), said(cut.until + timedelta(minutes=1, microseconds=-1))

    # ------------------------------------------------------------------ telling it

    def _tell(self, manager: OffDutyManager, now: datetime) -> bool:
        cut, alerts = self.cut, manager.alerts
        if cut is None or cut.away is None:
            return False
        if not alerts.notify:
            self.cut = None
            return True
        devices = manager.devices
        # Do not disturb can have held this for hours: one that went off duty since then is not missed any more.
        due = {d for d in cut.away if d in devices and self._should_be(devices[d])}
        still = {d for d in due if is_gone(self.hass, d)}
        changed = still != cut.away
        cut.total -= len(cut.away) - len(due)
        cut.away = still
        states = [devices[d] for d in still]
        if alerts.quiet_window and not any(s.must_stay_on and not s.rule.get(CONF_CAN_WAIT) for s in states):
            if not cut.held:
                cut.held = changed = True
                alerts.log_held(lambda reason: manager.log_summary("held_back", reason))
            return changed
        # What cannot wait first, then the rest of what must stay on.
        states.sort(key=lambda s: (not s.must_stay_on, bool(s.rule.get(CONF_CAN_WAIT)), s.name.casefold()))
        known = [state for state in states if alerts.knows_missing(state)]
        fresh = [state for state in states if state not in known]
        alerts.power_cut(self.between(cut), cut.total, fresh, known, now)
        must = {state.device_id for state in fresh if state.must_stay_on}
        quiet = {state.device_id for state in fresh if state.must_stay_on and not (state.missing or state.switched_off)}
        self.told = Told(now, must, quiet) if must else None
        self.cut = None
        return True

    def covers(self, device_ids: list[str], now: datetime) -> bool:
        """Whether the message about the power cut told of all of these a moment ago."""
        return bool(self.told and device_ids and now - self.told.at < TOLD and self.told.devices.issuperset(device_ids))

    def still_gone(self, manager: OffDutyManager) -> set[str]:
        """The devices the message named that are not back."""
        return {d for d in self.told.devices if d in manager.devices and is_gone(self.hass, d)} if self.told else set()

    def uncover(self, device_ids: list[str]) -> None:
        """From here on these have alerts of their own, whatever was told."""
        if self.told:
            self.told.devices.difference_update(device_ids)
            self.told.quiet.difference_update(device_ids)

    def _follow(self, manager: OffDutyManager, now: datetime) -> bool:
        """Tell of the devices that were named, and came back before there was an alert that says so when it ends."""
        told = self.told
        if told is None or self._started is None:
            return False
        before = told.saved()
        for device_id in list(told.devices):
            state = manager.devices.get(device_id)
            if state is None or not state.must_stay_on or state.maintenance:
                self.uncover([device_id])
            elif state.missing or state.switched_off:
                told.quiet.discard(device_id)
            elif not is_gone(self.hass, device_id):
                if device_id in told.quiet:
                    told.back.add(device_id)
                    told.back_at = told.back_at or now
                # When it goes again that is something new.
                self.uncover([device_id])
        if told.back and (not told.quiet or now - told.back_at >= TOGETHER):
            if not manager.alerts.answer_waits(told.at):
                back = [d for d in told.back if d in manager.devices]
                manager.alerts.power_back(
                    sorted(manager.devices[d].name for d in back),
                    sorted(manager.devices[d].name for d in back if d in told.named),
                    manager.escalation.got(told.step),
                )
                told.back, told.back_at = set(), None
        if not told.devices and not told.back:
            self.told = None
            return True
        return told.saved() != before


def _last_state(hass: HomeAssistant) -> datetime | None:
    """The newest state from before this run of the recorder. Runs in the recorder's executor."""
    from homeassistant.components.recorder.db_schema import States  # noqa: PLC0415
    from homeassistant.helpers.recorder import get_instance, session_scope  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    start = get_instance(hass).recorder_runs_manager.recording_start.timestamp()
    newest = select(States.last_updated_ts).where(States.last_updated_ts < start)
    with session_scope(hass=hass, read_only=True) as session:
        found = session.execute(newest.order_by(States.last_updated_ts.desc()).limit(1)).scalar()
    return dt_util.utc_from_timestamp(found) if found else None


async def async_power(hass: HomeAssistant, reloading: bool, stored: Any) -> Power:
    """The one of this run of Home Assistant. After a start of it a new one, with what the store has."""
    data = hass.data.setdefault(DOMAIN, {})
    power: Power | None = data.get("power")
    if power is None or not reloading:
        power = data["power"] = Power(hass, await hass.async_add_executor_job(boot_id))
        # While Home Assistant runs, only Off Duty was gone: nothing happened to the house.
        if not reloading:
            power.restore(stored)
    power.leaving = False
    return power
