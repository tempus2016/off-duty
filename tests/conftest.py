"""Fixtures: a fake one-device-per-entry integration ("fake_tv") that Off Duty can unload."""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

import pytest
from homeassistant import config_entries
from homeassistant.components import frontend
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry, ConfigFlow
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockPlatform,
    mock_component,
    mock_integration,
    mock_platform,
)

# pytest-aiohttp has a fixture of this name too, whose web server takes no new paths once it runs. Which of
# the two wins depends on the order the plugins were installed in. A name in this file always wins.
from pytest_homeassistant_custom_component.plugins import aiohttp_client  # noqa: F401

from custom_components.off_duty.const import DOMAIN

FAKE = "fake_tv"

# Home Assistant's `ai_task` imports `camera`, which needs a library for JPEG pictures that is not installed for tests.
# No test here has a picture.
if "turbojpeg" not in sys.modules:
    sys.modules["turbojpeg"] = ModuleType("turbojpeg")
    sys.modules["turbojpeg"].TurboJPEG = object  # type: ignore[attr-defined]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture(autouse=True)
def frontend_is_loaded(hass: HomeAssistant) -> None:
    """Off Duty depends on the frontend, whose built files are not installed for tests."""
    mock_component(hass, "frontend")
    mock_component(hass, "panel_custom")
    # What the frontend keeps of the scripts every page loads: the dashboard card is one.
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = frontend.UrlManager(lambda change, url: None, [])


class FakeFlow(ConfigFlow):
    VERSION = 1

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> Any:
        """Ask to sign in again, as an integration does whose password is refused."""
        return self.async_show_form(step_id="reauth")


@pytest.fixture(autouse=True)
def drop_fake_handlers() -> Any:
    """Remove the fake flow handlers install_fake registered.

    The real one comes back when there was one: a module that is imported already does not register it again.
    """
    real = dict(config_entries.HANDLERS)
    yield
    for domain in [d for d, flow in config_entries.HANDLERS.items() if flow is FakeFlow]:
        config_entries.HANDLERS.pop(domain)
        if domain in real:
            config_entries.HANDLERS[domain] = real[domain]


class FakeSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, key: str, domain: str = FAKE) -> None:
        self._attr_unique_id = f"{key}_power"
        self._attr_native_value = 42
        self._attr_device_info = DeviceInfo(identifiers={(domain, key)}, name=key.replace("_", " ").title())


def install_fake(hass: HomeAssistant, domain: str = FAKE) -> None:
    async def setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        # True: Home Assistant tries again by itself. "error" and "auth": it does not.
        if (fail := hass.data.get(f"{domain}_fail")) == "auth":
            raise ConfigEntryAuthFailed("wrong password")
        if fail == "error":
            raise ConfigEntryError("device said no")
        if fail:
            raise ConfigEntryNotReady("device is off")
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
        return True

    async def unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, ["sensor"])

    async def sensor_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add_entities) -> None:
        add_entities([FakeSensor(key, domain) for key in entry.data["devices"]])

    # Custom: a built-in integration may not return a boolean from these since Home Assistant 2026.12.
    module = MockModule(domain, async_setup_entry=setup_entry, async_unload_entry=unload_entry)
    mock_integration(hass, module, built_in=False)
    mock_platform(hass, f"{domain}.sensor", MockPlatform(async_setup_entry=sensor_setup_entry))
    mock_platform(hass, f"{domain}.config_flow", None)
    config_entries.HANDLERS[domain] = FakeFlow


async def add_fake_entry(hass: HomeAssistant, devices: list[str], domain: str = FAKE) -> MockConfigEntry:
    entry = MockConfigEntry(domain=domain, data={"devices": devices}, title=devices[0])
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def add_off_duty(hass: HomeAssistant, devices: dict[str, dict], **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Off Duty",
        data={},
        options={"devices": devices, "boot_delay": 60, "missing_minutes": 5, **options},
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return entry


def device_id(hass: HomeAssistant, key: str, domain: str = FAKE) -> str:
    from homeassistant.helpers import device_registry as dr

    devices = dr.async_get(hass).async_get_devices(identifiers={(domain, key)})
    assert len(devices) == 1
    return devices[0].id


async def evaluate(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_evaluate()
    await hass.async_block_till_done()
