"""The Off Duty sidebar panel: serves its script and adds or removes the sidebar entry."""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, PANEL_ELEMENT, PANEL_STATIC_URL, PANEL_URL_PATH

_FILE = Path(__file__).parent / "www" / "off-duty-panel.js"


def _digest() -> str:
    """Changes when the script or one of its translations does."""
    found = hashlib.sha256()
    for file in (_FILE, *sorted(_FILE.parent.glob("i18n/*.json"))):
        found.update(file.read_bytes())
    return found.hexdigest()[:10]


async def async_serve_panel(hass: HomeAssistant) -> None:
    """Serve the panel's script. Once per Home Assistant run: a static path cannot be removed."""
    await hass.http.async_register_static_paths([StaticPathConfig(PANEL_STATIC_URL, str(_FILE.parent), False)])


async def async_add_panel(hass: HomeAssistant) -> None:
    """Add the sidebar entry. Does nothing when it is there already.

    It stays registered while Off Duty reloads after an options change, or the panel would close
    under the person who just saved a rule in it.
    """
    if frontend.async_panel_exists(hass, PANEL_URL_PATH):
        return
    # The hash makes browsers fetch the script and its translations again after an update.
    digest = await hass.async_add_executor_job(_digest)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Off Duty",
        sidebar_icon="mdi:sleep",
        module_url=f"{PANEL_STATIC_URL}/{_FILE.name}?v={digest}",
        require_admin=True,
        # Configure on the integration's page opens the panel too.
        config_panel_domain=DOMAIN,
        handle_safe_area=True,
    )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
