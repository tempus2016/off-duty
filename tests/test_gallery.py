"""The rule gallery of the docs site: docs/rule-gallery.md, and the files in docs/gallery/ that *Import* takes.

A file there is for any house. So it is a rule for a label, which the reader makes, and it names nothing of the
house it was written in. What fails here says what is wrong with the file, or what the page has to say about it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_try_it import _node

DOCS = Path(__file__).parent.parent / "docs"
PAGE = (DOCS / "rule-gallery.md").read_text(encoding="utf-8")
FILES = sorted((DOCS / "gallery").iterdir())
each_file = pytest.mark.parametrize("file", FILES, ids=lambda file: file.stem)

# All a file may have. No name of a device, no settings, no modes, not when or where it was written.
OF_THE_FILE = {"format", "format_version", "options_version", "groups"}
# All a rule there may say. Everything else is of one house (an entity, a person, a device, a room, a calendar, an
# address, a template, a note), or acts on something else (automations, a signal over the network). When a new key is
# neither of the two, add it.
OF_THE_RULE = {
    "rule",
    "join",
    "second",
    "conditions",
    "condition",
    "start",
    "end",
    "days",
    "on_duty",
    "weeks",
    "start_offset",
    "end_offset",
    "below",
    "minutes",
    "wait",
    "waits",
    "wait_else",
    "from",
    "to",
    "boot_delay",
    "tries",
    "mark_only",
    "charge_reminder",
    "exercise_reminder",
}
KINDS = {"times", "weeks", "dates", "sun_down", "away", "not", "combined"}


def _file(file: Path) -> dict[str, Any]:
    return json.loads(file.read_text(encoding="utf-8"))


def _about(file: Path) -> str:
    """What the page says about a file: from its heading to the next one."""
    parts = [part for part in re.split(r"^##+ ", PAGE, flags=re.M) if f"(gallery/{file.name})" in part]
    assert len(parts) == 1, f"docs/rule-gallery.md needs one part with a link to gallery/{file.name}"
    return parts[0]


def _everything_in(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [found for one in value for found in _everything_in(one)]
    if not isinstance(value, dict):
        return []
    return [value, *(found for one in value.values() for found in _everything_in(one))]


def test_the_page_and_the_folder_go_together() -> None:
    assert FILES
    assert all(re.fullmatch(r"[a-z0-9-]+\.json", file.name) for file in FILES), "small letters, numbers and dashes"
    assert set(re.findall(r"\(gallery/([^)]*)\)", PAGE)) == {file.name for file in FILES}
    labels = [_file(file)["groups"][0]["label"]["name"].casefold() for file in FILES]
    assert len(labels) == len(set(labels)), "two files for the same label: the second would replace the first"


@each_file
def test_a_file_is_for_any_house(file: Path) -> None:
    found = _file(file)
    assert set(found) == OF_THE_FILE, "only these, or the file says something about the house it is from"
    assert len(found["groups"]) == 1, "one rule in a file"
    (group,) = found["groups"]
    assert set(group) == {"label", "rule"}
    assert set(group["label"]) == {"name"}, "not the ID the label has in one house"
    for part in _everything_in(group["rule"]):
        assert set(part) <= OF_THE_RULE, "of one house, or acts on something else: see OF_THE_RULE"
        assert part.get("rule", "times") in KINDS
    # As Off Duty itself would keep it, for a label and for one device.
    assert GROUP_RULE_SCHEMA(group["rule"]) == group["rule"]
    assert RULE_SCHEMA(group["rule"]) == group["rule"]


@each_file
def test_the_page_says_what_is_in_the_file(file: Path, tmp_path: Path) -> None:
    (group,) = _file(file)["groups"]
    about, rule = _about(file), group["rule"]
    assert f"**{group['label']['name']}**" in about, "the page names the label, in bold"
    # In the words of the panel itself.
    script = """
      const panel = Object.create(Panel.prototype);
      Object.assign(panel, { _hass: { ...house.hass, locale: { language: "en-GB", time_format: "24" } }, _data: house.snapshot() });
      return panel._rule(given[0]).replace(/\\s/g, " ");
    """
    # Node.js of one version writes "Sept", and of another "Sep".
    words, about = (text.replace("Sept,", "Sep,") for text in (_node(tmp_path, script, rule), about))
    assert f"*{words}.*" in about, "the page says what the rule does, in the words of the panel"
    # What those words leave out.
    for key, unit in (("charge_reminder", "days"), ("exercise_reminder", "days"), ("minutes", "minutes")):
        assert key not in rule or f"{rule[key]} {unit}" in about


@each_file
async def test_import_takes_the_file(hass: HomeAssistant, hass_ws_client: Any, file: Path) -> None:
    """In the real Off Duty, in a house that has the label and nothing else of the page."""
    install_fake(hass)
    await add_fake_entry(hass, ["thing"])
    await add_fake_entry(hass, ["freezer"])
    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set("person.somebody", "home", {"device_trackers": ["device_tracker.phone"]})
    must = {"rule": "must_stay_on"}
    entry = await add_off_duty(hass, {device_id(hass, "freezer"): must})
    client = await hass_ws_client(hass)

    async def ask(command: str, **data: Any) -> Any:
        await client.send_json_auto_id(
            {"type": f"off_duty/import/{command}", "text": file.read_text(encoding="utf-8"), **data}
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    (group,) = _file(file)["groups"]
    (item,) = (await ask("check"))["items"]
    assert item["status"] == "not_found", "without the label it is left out"

    label = lr.async_get(hass).async_create(group["label"]["name"])
    for name in ("thing", "freezer"):
        dr.async_get(hass).async_update_device(device_id(hass, name), labels={label.label_id})
    looked = await ask("check")
    (item,) = looked["items"]
    assert (item["status"], item["kind"]) == ("new", "label")
    assert (item["acts"], item["missing"], item["template"], item["stay_on"]) == ([], [], False, False)
    assert looked["settings"] == []
    await ask("apply", groups=[0])
    await hass.async_block_till_done()
    rules = entry.runtime_data.rules
    assert rules[device_id(hass, "thing")] == group["rule"]
    # One that must stay on has a rule of its own, and that one goes first.
    assert rules[device_id(hass, "freezer")] == must
