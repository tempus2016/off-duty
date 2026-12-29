"""What is known about some kinds of devices: the file, and the hints the rule editor gets (`known_devices.py`)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.off_duty import known_devices
from custom_components.off_duty.boot import LONGEST
from custom_components.off_duty.const import NEVER_UNLOAD
from custom_components.off_duty.known_devices import FACTS, FILE, SCHEMA, facts, read

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake

ENTRIES: list[dict[str, Any]] = json.loads(FILE.read_text(encoding="utf-8"))
SOURCE = "https://example.com/manual"
ONE = {"integration": FAKE, "source": SOURCE, "where": "Page 1"}
MANUAL = {"rule": "manual"}


def _name(entry: dict[str, Any]) -> str:
    return "-".join([entry["integration"], entry.get("model", ""), *(fact for fact in FACTS if fact in entry)])


# ---------------------------------------------------------------------- the file


@pytest.mark.parametrize("entry", ENTRIES, ids=_name)
def test_each_entry_can_be_checked(entry: dict[str, Any]) -> None:
    assert SCHEMA([entry]) == [entry]
    assert sum(fact in entry for fact in FACTS) == 1
    source = urlparse(entry["source"])
    assert source.scheme == "https" and source.hostname and source.path.strip("/"), "a page, not a site"
    assert len(entry["where"]) > 20, "the place in the source, in words"
    if source.hostname == "github.com":
        # A branch goes on, and the lines with it.
        assert re.search(r"/blob/([0-9a-f]{40}|\d{4}\.\d+\.\d+)/.+#L\d+", entry["source"])
    assert entry["integration"] not in NEVER_UNLOAD, "nothing to fill in for a hub"


def test_nothing_is_said_twice() -> None:
    """Two entries that both fit a device would make the order of the file decide."""
    for fact in FACTS:
        said = [e for e in ENTRIES if fact in e]
        keys = [(e["integration"], e.get("manufacturer", "").casefold(), e.get("model")) for e in said]
        assert len(keys) == len(set(keys))
        # One for every model of an integration leaves nothing to say about a single one.
        for entry in said:
            if "model" not in entry:
                assert sum(e["integration"] == entry["integration"] for e in said) == 1


def test_a_boot_delay_is_for_named_models() -> None:
    assert all("model" in e and "manufacturer" in e for e in ENTRIES if "boot_delay" in e)


@pytest.mark.parametrize(
    "wrong",
    [
        {},
        {"boot_delay": 60, "one_thing": True},
        {"boot_delay": 0},
        {"boot_delay": LONGEST + 1},
        {"boot_delay": True},
        {"boot_delay": 60.5},
        {"boot_delay": "60"},
        {"one_thing": False},
        {"one_thing": 1},
        {"leaves_network": "yes"},
        {"one_thing": True, "source": "http://example.com/manual"},
        {"one_thing": True, "source": "https://example.com"},
        {"one_thing": True, "source": "javascript:alert(1)"},
        {"one_thing": True, "source": "https://example.com/a b"},
        {"one_thing": True, "source": "https://user@example.com/a"},
        {"one_thing": True, "source": None},
        {"one_thing": True, "where": ""},
        {"one_thing": True, "integration": "Fake TV"},
        {"one_thing": True, "manufacturer": ""},
        {"one_thing": True, "guess": 5},
        {"one_thing": True, "model": "X1"},
        {"one_thing": True, "model": "^X1"},
        {"one_thing": True, "model": "^X1|P1$"},
        {"one_thing": True, "model": "^.*$"},
        {"one_thing": True, "model": "^.+$"},
        {"one_thing": True, "model": "^(X1|.*)$"},
        {"one_thing": True, "model": "^(X1$"},
    ],
)
def test_what_is_refused(wrong: dict[str, Any]) -> None:
    with pytest.raises(vol.Invalid):
        SCHEMA([{**ONE, **wrong}])


def test_what_is_taken() -> None:
    for right in ({"one_thing": True}, {"boot_delay": 900, "model": "^(X1|P1) ?[A-Z]*$"}, {"leaves_network": True}):
        assert SCHEMA([{**ONE, **right}])


# ---------------------------------------------------------------------- which entries fit


def test_the_devices_it_is_about() -> None:
    def said(*device: str | None) -> dict[str, Any]:
        return {fact: found["value"] for fact, found in facts(ENTRIES, *device).items()}

    assert said("fritz", "FRITZ!", "FRITZ!Repeater 1200 AX") == {"boot_delay": 120}
    assert said("fritz", "fritz!", "FRITZ!Repeater 3000") == {"boot_delay": 120}
    for other in ("FRITZ!Repeater 3000 AX", "FRITZ!Repeater 1200", "FRITZ!Box 7590", "FRITZ!Box Tracked device", None):
        assert said("fritz", "FRITZ!", other) == {}
    assert said("fritz", None, "FRITZ!Repeater 3000") == {}
    assert said("arcam_fmj", "Arcam", "Arcam FMJ AVR") == {"one_thing": True, "leaves_network": True}
    assert said("bambu_lab", "Bambu Lab", "X1C") == {"one_thing": True}
    assert said("bambu_lab", "MakerWorld", "Creator profile") == {}
    assert said("another", "Arcam", "Arcam FMJ AVR") == {}


# ---------------------------------------------------------------------- a file that is not right


@pytest.mark.parametrize("text", ["", "{", "{}", "[1]", '[{"integration": "tv"}]', "[" * 100000, "\udcff"])
def test_a_broken_file_is_no_hints(tmp_path: Path, caplog: pytest.LogCaptureFixture, text: str) -> None:
    file = tmp_path / "known.json"
    file.write_bytes(text.encode("utf-8", "surrogateescape"))
    assert read(file) == []
    assert caplog.text.count("The list of known devices cannot be read") == 1


def test_no_file_is_no_hints(tmp_path: Path) -> None:
    assert read(tmp_path / "gone.json") == []


async def test_off_duty_starts_without_it(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(known_devices.read, "__defaults__", (tmp_path / "gone.json",))
    await _house(hass, [])
    assert _known(hass, "tv") == {}


async def test_it_is_read_once_and_not_in_the_event_loop(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []

    def reading() -> list[dict[str, Any]]:
        try:
            asyncio.get_running_loop()
            calls.append(True)
        except RuntimeError:
            calls.append(False)
        return []

    monkeypatch.setattr(known_devices, "read", reading)
    od = await _house(hass, None)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert calls == [False]


# ---------------------------------------------------------------------- the hints for the editor


async def _house(
    hass: HomeAssistant, entries: list[dict[str, Any]] | None, rules: dict[str, dict] | None = None
) -> Any:
    """A TV with a soundbar and a remote on the same entry, linked to it."""
    install_fake(hass)
    await add_fake_entry(hass, ["tv", "soundbar", "remote"])
    registry = dr.async_get(hass)
    for part in ("soundbar", "remote"):
        registry.async_update_device(device_id(hass, part), via_device_id=device_id(hass, "tv"))
    od = await add_off_duty(hass, {device_id(hass, key): rule for key, rule in (rules or {}).items()})
    if entries is not None:
        hass.data["off_duty_known_devices"] = entries
    return od


def _known(hass: HomeAssistant, key: str) -> dict[str, Any]:
    manager = hass.config_entries.async_loaded_entries("off_duty")[0].runtime_data
    return manager.device_info(device_id(hass, key))["known"]


WHOLE = [{**ONE, "one_thing": True}]
SAID = {"one_thing": {"value": True, "source": SOURCE}}


async def test_one_thing_is_said_of_the_thing_and_not_of_its_parts(hass: HomeAssistant) -> None:
    await _house(hass, WHOLE)
    assert _known(hass, "tv") == SAID
    assert _known(hass, "soundbar") == {}


@pytest.mark.parametrize(
    ("rules", "said"),
    [
        ({"tv": MANUAL}, SAID),
        ({"soundbar": MANUAL}, SAID),
        ({"soundbar": {"rule": "must_stay_on"}}, {}),
        ({"tv": {"rule": "must_stay_on"}}, SAID),
        # Nobody left who would follow.
        ({"soundbar": MANUAL, "remote": MANUAL}, {}),
    ],
)
async def test_not_where_a_device_must_stay_on(hass: HomeAssistant, rules: dict[str, dict], said: dict) -> None:
    await _house(hass, WHOLE, rules)
    assert _known(hass, "tv") == said


async def test_a_device_alone_has_nothing_to_include(hass: HomeAssistant) -> None:
    await _house(hass, WHOLE)
    await add_fake_entry(hass, ["radio"])
    assert _known(hass, "radio") == {}


async def test_nothing_for_a_hub_or_a_device_that_is_gone(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    od = await _house(hass, [{**ONE, "boot_delay": 90}])
    assert _known(hass, "tv") == {"boot_delay": {"value": 90, "source": SOURCE}}
    assert od.runtime_data.device_info("gone")["known"] == {}
    monkeypatch.setattr(known_devices, "NEVER_UNLOAD", frozenset({FAKE}))
    assert _known(hass, "tv") == {}


async def test_only_for_administrators_and_it_changes_no_rule(
    hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any
) -> None:
    od = await _house(hass, [{**ONE, "boot_delay": 90}], {"tv": MANUAL})
    client = await hass_ws_client(hass)
    ask = {"type": "off_duty/device", "device_id": device_id(hass, "tv")}
    await client.send_json_auto_id(ask)
    assert (await client.receive_json())["result"]["known"] == {"boot_delay": {"value": 90, "source": SOURCE}}
    assert od.options["devices"] == {device_id(hass, "tv"): MANUAL}
    assert od.runtime_data.delay_of(device_id(hass, "tv"), MANUAL) == 60
    hass_admin_user.groups = []
    await client.send_json_auto_id(ask)
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
