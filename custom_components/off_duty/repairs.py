"""The buttons on Off Duty's Repairs issues: an issue can be solved where it is shown.

- *did not come back*: Try again now, Change its rule, Ignore until it is back.
- *is missing* and *is switched off* (must stay on): I am working on it, Ignore.
- *is still marked as being worked on*: The work is finished.

Every choice calls what the panel calls. A choice that did not solve the problem ends with a text that says
so and leaves the issue where it is: the manager takes it away when the device is back. Off Duty may have
started again while the dialog was open, so each step looks the device up anew.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .alerts import MISSING, NOT_BACK, SWITCHED_OFF, WORKED_ON
from .const import DOMAIN, PANEL_URL_PATH

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, str | int | float | None] | None
) -> RepairsFlow:
    """The dialog behind an issue. Home Assistant only asks for issues that were raised as fixable."""
    device_id = str((data or {}).get("device_id") or "")
    kind = issue_id.removesuffix(f"_{device_id}")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    about = dict(issue.translation_placeholders or {}) if issue else {}
    if device_id and kind == NOT_BACK:
        return NotBackFlow(device_id, about)
    if device_id and kind in (MISSING, SWITCHED_OFF):
        return WorkingFlow(device_id, about, kind)
    if device_id and kind == WORKED_ON:
        return WorkDoneFlow(device_id, about)
    return ConfirmRepairFlow()


class _DeviceFlow(RepairsFlow):
    """A dialog about one watched device."""

    def __init__(self, device_id: str, about: dict[str, str]) -> None:
        self._device_id = device_id
        # Kept from the start: the issue may be gone by the time a text needs the name.
        self._about = {"name": "?", **about}

    def _device(self) -> tuple[OffDutyManager, DeviceState]:
        """The device as it is now. Ends the dialog with a text when there is nothing to ask any more."""
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise AbortFlow("not_running", self._about)
        manager: OffDutyManager = entries[0].runtime_data
        state = manager.devices.get(self._device_id)
        if state is None:
            raise AbortFlow("gone", self._about)
        return manager, state

    def _end(self, reason: str, **more: str) -> RepairsFlowResult:
        """End with a text. The issue stays, and the manager takes it away when the problem is over."""
        return self.async_abort(reason=reason, description_placeholders={**self._about, **more})

    def _ignore(self) -> RepairsFlowResult:
        """What Ignore on the issue does: it stays, out of sight, and its notification is not repeated.

        When the problem is over the issue is deleted, so the next time it is a new one.
        """
        if ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id) is not None:
            ir.async_ignore_issue(self.hass, DOMAIN, self.issue_id, True)
        return self._end("ignored")


class NotBackFlow(_DeviceFlow):
    """Did not come back: try again, change the rule or ignore."""

    def _expected(self) -> tuple[OffDutyManager, DeviceState]:
        manager, state = self._device()
        if not state.not_back:
            raise AbortFlow("back", self._about)
        return manager, state

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        _, state = self._expected()
        since = dt_util.as_local(state.expected_since).strftime("%H:%M") if state.expected_since else "?"
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        # With what its integration said when it did not start, if it said anything.
        failed = entry is not None and entry.state is not ConfigEntryState.LOADED and entry.reason
        return self.async_show_menu(
            step_id="not_started" if failed else "init",
            menu_options=["again", "change_rule", "ignore"],
            description_placeholders={**self._about, "since": since, "error": str(entry.reason) if failed else ""},
        )

    async def async_step_not_started(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """The same menu under another text. Home Assistant wants a step for every text it shows."""
        return await self.async_step_init(user_input)

    async def async_step_again(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """Try again now."""
        manager, _ = self._expected()
        result = await manager.async_start_again(self._device_id)
        if result == "back":
            return self.async_create_entry(data={})
        return self._end(result)

    async def async_step_change_rule(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """Change its rule: a dialog cannot open the panel, so it gives the way there."""
        self._expected()
        return self._end("change_rule", url=f"/{PANEL_URL_PATH}?edit={self._device_id}")

    async def async_step_ignore(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """Ignore until it is back."""
        self._expected()
        return self._ignore()


class WorkingFlow(_DeviceFlow):
    """A must-stay-on device is missing or switched off: somebody works on it."""

    def __init__(self, device_id: str, about: dict[str, str], kind: str) -> None:
        super().__init__(device_id, about)
        self._kind = kind

    def _alerted(self) -> tuple[OffDutyManager, DeviceState]:
        manager, state = self._device()
        if not state.must_stay_on or not getattr(state, self._kind):
            raise AbortFlow("over", self._about)
        return manager, state

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        # A menu, not a button: nobody should stop the alerts about a freezer by closing a dialog.
        self._alerted()
        return self.async_show_menu(
            step_id="init", menu_options=["working", "ignore"], description_placeholders=self._about
        )

    async def async_step_working(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        """I am working on it: no alerts and no turning on, until somebody says the work is done."""
        manager, _ = self._alerted()
        await manager.async_start_maintenance([self._device_id])
        return self.async_create_entry(data={})

    async def async_step_ignore(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        self._alerted()
        return self._ignore()


class WorkDoneFlow(_DeviceFlow):
    """A must-stay-on device has been marked as worked on for a long time: the work is finished."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        return await self.async_step_done()

    async def async_step_done(self, user_input: dict[str, Any] | None = None) -> RepairsFlowResult:
        manager, state = self._device()
        if not state.maintenance:
            return self._end("over")
        if user_input is None:
            return self.async_show_form(
                step_id="done", data_schema=vol.Schema({}), description_placeholders=self._about
            )
        await manager.async_end_maintenance([self._device_id])
        return self.async_create_entry(data={})
