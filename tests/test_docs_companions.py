"""The page about Zigbee, ESPHome and Frigate: its YAML is what Home Assistant accepts, and it does what it says.

The automation for Frigate is read from the page itself, so the page cannot go out of step with what is tested.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from homeassistant.components.automation.config import async_validate_config_item
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message, async_mock_service

PAGE = Path(__file__).parent.parent / "docs/zigbee-esphome-frigate.md"
CAMERA = "binary_sensor.off_duty_shed_camera"


def _blocks() -> list[Any]:
    return [yaml.safe_load(text) for text in re.findall(r"^```yaml\n(.*?)^```", PAGE.read_text(), re.M | re.S)]


def _automation() -> dict[str, Any]:
    (found,) = [block for block in _blocks() if "triggers" in block]
    return found


def _sent(calls: list[ServiceCall]) -> list[tuple[str, str]]:
    return [(call.data["topic"], call.data["payload"]) for call in calls]


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The MQTT client of Home Assistant looks after its connection with a timer of its own."""
    return True


@pytest.fixture
async def published(hass: HomeAssistant, mqtt_mock: Any) -> list[ServiceCall]:
    """What the automation of the page publishes, once it runs."""
    calls = async_mock_service(hass, "mqtt", "publish")
    assert await async_setup_component(hass, "automation", {"automation": _automation()})
    await hass.async_block_till_done()
    return calls


async def test_home_assistant_accepts_the_automation(hass: HomeAssistant, mqtt_mock: Any) -> None:
    config = await async_validate_config_item(hass, "frigate", _automation())
    assert config is not None
    assert config.validation_error is None


async def test_the_camera_follows_the_sensor(hass: HomeAssistant, published: list[ServiceCall]) -> None:
    hass.states.async_set(CAMERA, "off")
    await hass.async_block_till_done()
    published.clear()
    hass.states.async_set(CAMERA, "on")
    await hass.async_block_till_done()
    # Another reason for the same answer is no news.
    hass.states.async_set(CAMERA, "on", {"reason": "Its plug is off"})
    await hass.async_block_till_done()
    assert _sent(published) == [("frigate/shed/enabled/set", "OFF")]
    hass.states.async_set(CAMERA, "off")
    await hass.async_block_till_done()
    assert _sent(published)[1:] == [("frigate/shed/enabled/set", "ON")]


async def test_it_says_so_again_when_frigate_starts(hass: HomeAssistant, published: list[ServiceCall]) -> None:
    hass.states.async_set(CAMERA, "on")
    await hass.async_block_till_done()
    published.clear()
    async_fire_mqtt_message(hass, "frigate/available", "stopped")
    await hass.async_block_till_done()
    assert not published
    async_fire_mqtt_message(hass, "frigate/available", "online")
    await hass.async_block_till_done()
    assert _sent(published) == [("frigate/shed/enabled/set", "OFF")]


async def test_it_says_so_again_when_home_assistant_starts(hass: HomeAssistant, mqtt_mock: Any) -> None:
    calls = async_mock_service(hass, "mqtt", "publish")
    hass.set_state(CoreState.not_running)
    hass.states.async_set(CAMERA, "off")
    assert await async_setup_component(hass, "automation", {"automation": _automation()})
    await hass.async_block_till_done()
    assert not calls
    # The triggers are attached during the start, so the change of the sensor was before that.
    await hass.async_start()
    await hass.async_block_till_done()
    assert _sent(calls) == [("frigate/shed/enabled/set", "ON")]


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
async def test_without_an_answer_nothing_is_sent(
    hass: HomeAssistant, published: list[ServiceCall], state: str | None
) -> None:
    """While Off Duty starts again, and after the rule was deleted."""
    if state:
        hass.states.async_set(CAMERA, state)
    async_fire_mqtt_message(hass, "frigate/available", "online")
    await hass.async_block_till_done()
    assert not published


def test_the_setting_for_zigbee2mqtt_is_where_its_schema_has_it() -> None:
    """`availability.active.pause_on_backoff_gt` in lib/util/settings.schema.json of Zigbee2MQTT 2.14.4."""
    assert {"availability": {"enabled": True, "active": {"pause_on_backoff_gt": 5}}} in _blocks()
