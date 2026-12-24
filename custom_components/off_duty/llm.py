"""Voice for an assistant with a language model: the intents of `intent.py` as its tools.

Home Assistant finds this file by its name. Only for the Assist API, which is bounded by what the user
exposed, and only when the assistant may reach at least one watched device: otherwise the tools would
answer "no such device" to everything.
"""

from __future__ import annotations

from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import intent
from homeassistant.helpers.llm import LLM_API_ASSIST, IntentTool, LLMContext, Tool, ToolAnnotations

from .const import DOMAIN
from .intent import INTENT_LIST, INTENT_STATUS, INTENT_WAKE, reachable
from .trigger import running

_READS = ToolAnnotations(read_only=True, open_world=False)
# A wake sets an integration up again: nothing is lost, and a second one changes nothing.
_WAKES = ToolAnnotations(destructive=False, idempotent=True, open_world=False)

TOOLS = {
    INTENT_STATUS: ("Is a device off duty", _READS),
    INTENT_LIST: ("What is off duty", _READS),
    INTENT_WAKE: ("Wake a device", _WAKES),
}


@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    if api_id != LLM_API_ASSIST or not llm_context.assistant:
        return None
    manager = running(hass)
    if manager is None or not any(reachable(hass, llm_context.assistant, d) for d in manager.devices):
        return None
    tools: list[Tool] = [
        IntentTool(
            f"{DOMAIN}__{handler.intent_type}",
            handler,
            title=TOOLS[handler.intent_type][0],
            integration=DOMAIN,
            annotations=TOOLS[handler.intent_type][1],
        )
        for handler in intent.async_get(hass)
        if handler.intent_type in TOOLS
    ]
    return LLMTools(tools=tools)
