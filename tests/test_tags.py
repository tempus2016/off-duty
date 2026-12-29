"""NFC tags: what a scan does, who may, which links count, and that the id of a tag is nowhere."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.components.tag import async_scan_tag
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.off_duty import tags
from custom_components.off_duty.const import CONF_TAGS, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.tags import AGAIN, MAX_EACH, TAG_GONE, TAG_MUST_STAY_ON, TAG_TAKEN, TAG_TOO_MANY

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

# What must be nowhere: the id of a tag.
SECRET = "5ec2e7-0f-the-tag-id"
OTHER = "0therSecretTagId"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
MUST = {"rule": "must_stay_on"}
DEVICES = ("lounge_tv", "radio", "freezer")


class Home:
    """A TV that goes by its plug, a radio set by hand and a freezer that must stay on. Two tags, one without a name."""

    def __init__(self, hass: HomeAssistant, client: Any, freezer: FrozenDateTimeFactory, user: str) -> None:
        self.hass, self.client, self.clock, self.user = hass, client, freezer, user

    async def build(self) -> Home:
        hass = self.hass
        install_fake(hass)
        hass.states.async_set("switch.plug", "on")
        for key in DEVICES:
            await add_fake_entry(hass, [key])
        self.tv, self.radio, self.freezer = (device_id(hass, key) for key in DEVICES)
        assert await async_setup_component(hass, "tag", {})
        self.tag = await self.new_tag(SECRET, "Printer shelf")
        self.other = await self.new_tag(OTHER)
        self.od = await add_off_duty(hass, {self.tv: PLUG_OFF, self.radio: {"rule": "manual"}, self.freezer: MUST})
        await evaluate(hass, self.od)
        return self

    async def new_tag(self, tag_id: str, name: str | None = None) -> str:
        await self.hass.data["tag"].async_create_item({"tag_id": tag_id, **({"name": name} if name else {})})
        await self.hass.async_block_till_done()
        registry = er.async_get(self.hass)
        return registry.async_get(registry.async_get_entity_id("tag", "tag", tag_id)).id

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def links(self) -> list[tuple[str, str, str]]:
        return [(link["tag"], link["device"], link["does"]) for link in self.od.options.get(CONF_TAGS, [])]

    def off(self, device: str | None = None) -> bool:
        return self.manager.devices[device or self.tv].off_duty

    def shown(self, device: str | None = None) -> list[dict[str, Any]]:
        devices = self.manager.snapshot()["devices"]
        return next(one["tags"] for one in devices if one["id"] == (device or self.tv))

    def log(self, action: str = "tag") -> list[str]:
        return [line["reason"] for line in self.manager.log if line["action"] == action]

    async def call(self, command: str, **data: Any) -> dict[str, Any]:
        await self.client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await self.client.receive_json()
        await self.hass.async_block_till_done()
        return answer

    async def link(self, does: str, tag: str | None = None, device: str | None = None) -> str | None:
        """Link a tag. Returns why not, or None."""
        answer = await self.call("tag/link", device_id=device or self.tv, tag=tag or self.tag, does=does)
        return None if answer["success"] else answer["error"]["code"]

    async def scan(self, tag_id: str = SECRET, context: Context | None = None, later: float = 60) -> None:
        self.clock.tick(later)
        # Home Assistant's own way, as the webhook of a phone calls it.
        await async_scan_tag(self.hass, tag_id, "a-phone", context or Context(user_id=self.user))
        await self.hass.async_block_till_done()

    async def plug(self, state: str) -> None:
        self.hass.states.async_set("switch.plug", state)
        await evaluate(self.hass, self.od)


@pytest.fixture
async def home(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User, freezer: FrozenDateTimeFactory) -> Home:
    # The hours of the clock count nowhere here, but a day that begins would save the store.
    # After the client is there: its token counts from the real time.
    client = await hass_ws_client(hass)
    freezer.move_to("2026-12-29T12:00:00+00:00")
    return await Home(hass, client, freezer, hass_admin_user.id).build()


# ---------------------------------------------------------------------- what a scan does


async def test_a_tag_wakes_the_device_as_the_button_does(home: Home) -> None:
    await home.plug("off")
    assert home.off()
    assert await home.link("wake") is None
    assert home.links == [(home.tag, home.tv, "wake")]
    assert home.off(), "linking a tag changes nothing by itself"
    await home.scan()
    assert not home.off() and home.manager.devices[home.tv].woken
    assert home.log() == ["Printer shelf"] and "Woken by hand" in home.log("on_duty")
    # Somebody did it, so it counts for a better rule.
    assert len(home.manager.devices[home.tv].wakes.at) == 1
    # Until its rule next changes, as with the button.
    await home.plug("on")
    await home.plug("off")
    assert home.off()


async def test_a_scan_nobody_stands_for_is_no_person(home: Home) -> None:
    await home.plug("off")
    await home.link("wake")
    await home.scan(context=Context())
    assert not home.off() and home.manager.devices[home.tv].wakes.at == []


async def test_a_tag_sets_it_off_duty_by_hand(home: Home) -> None:
    await home.link("off")
    await home.scan()
    assert home.off() and home.manager.overrides[home.tv] == {"until": None, "until_seen": False}
    entry = home.hass.config_entries.async_entries("fake_tv")[0]
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_a_device_that_is_off_duty_already_is_not_set_by_hand(home: Home) -> None:
    """Or it would stay off duty after its plug is on again."""
    await home.plug("off")
    await home.link("off")
    await home.scan()
    assert home.off() and home.manager.overrides == {}
    await home.plug("on")
    assert not home.off()


async def test_switching_between_the_two_leaves_nothing_behind(home: Home) -> None:
    """Off duty by its rule, woken, and back: then its rule decides, and not something set by hand."""
    await home.link("switch")
    await home.plug("off")
    await home.scan()
    assert not home.off()
    await home.scan()
    assert home.off() and home.manager.overrides == {}
    await home.plug("on")
    assert not home.off()
    # With a rule that says on duty it is by hand, and the next scan ends that.
    await home.scan()
    assert home.off() and home.tv in home.manager.overrides
    await home.scan()
    assert not home.off() and home.manager.overrides == {}


async def test_what_was_set_by_hand_before_a_wake_for_a_while_goes_on(home: Home) -> None:
    await home.link("off")
    await home.manager.async_start_holiday([home.tv], None)
    await home.manager.async_wake([home.tv], dt_util.utcnow() + timedelta(hours=1))
    assert not home.off()
    await home.scan()
    assert home.off() and home.manager.on_holiday == [home.tv]


async def test_a_rule_that_waits_does_not_wait_for_a_tag(home: Home) -> None:
    devices = {**home.od.options["devices"], home.tv: {**PLUG_OFF, "wait": 30}}
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "devices": devices})
    await home.hass.async_block_till_done()
    await home.link("off")
    await home.plug("off")
    assert not home.off() and home.manager.devices[home.tv].waiting_until
    await home.scan()
    assert home.off() and home.manager.overrides == {}


async def test_during_a_pause(home: Home) -> None:
    """What would be off duty counts as that: the first scan wakes, and nothing is unloaded."""
    await home.link("switch")
    await home.plug("off")
    await home.manager.async_pause()
    assert not home.off() and home.manager.devices[home.tv].paused_off
    await home.scan()
    state = home.manager.devices[home.tv]
    assert state.woken and not state.paused_off and home.manager.overrides == {}


# ---------------------------------------------------------------------- twice, and at the wrong moment


async def test_a_phone_that_sends_a_scan_twice(home: Home) -> None:
    await home.link("switch")
    await home.scan()
    assert home.off()
    for _ in range(4):
        # Also a reader that goes on sending while the tag lies on it.
        await home.scan(later=AGAIN.total_seconds() - 1)
        assert home.off()
    assert len(home.log()) == 1
    await home.scan(later=AGAIN.total_seconds())
    assert not home.off()
    # A clock that was set back does not stop the tag.
    home.clock.move_to("2026-12-28T12:00:00+00:00")
    await home.scan(later=0)
    assert home.off()


async def test_a_scan_while_off_duty_reloads(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody saves a setting at the moment of the scan: it is done afterwards, once."""
    await home.link("off")
    hold, stop = asyncio.Event(), home.manager.async_stop

    async def slow(restore: bool) -> None:
        await hold.wait()
        await stop(restore=restore)

    monkeypatch.setattr(home.manager, "async_stop", slow)
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, "boot_delay": 30})
    await asyncio.sleep(0)
    assert home.od.setup_lock.locked()
    home.clock.tick(60)
    home.hass.bus.async_fire("tag_scanned", {"tag_id": SECRET}, context=Context(user_id=home.user))
    await asyncio.sleep(0)
    assert home.log() == []
    hold.set()
    await home.hass.async_block_till_done()
    assert home.off() and home.log() == ["Printer shelf"]


async def test_while_off_duty_is_not_there(home: Home, caplog: pytest.LogCaptureFixture) -> None:
    await home.link("off")
    await home.hass.config_entries.async_unload(home.od.entry_id)
    await home.scan()
    await home.hass.config_entries.async_setup(home.od.entry_id)
    await home.hass.async_block_till_done()
    assert not home.off() and home.log() == []
    await home.hass.config_entries.async_remove(home.od.entry_id)
    await home.scan()
    assert "Traceback" not in caplog.text


async def test_events_that_are_no_scan_of_ours(home: Home, caplog: pytest.LogCaptureFixture) -> None:
    await home.link("off")
    for data in ({}, {"tag_id": None}, {"tag_id": [SECRET]}, {"tag_id": "nobody"}, {"tag_id": home.tag}):
        home.hass.bus.async_fire("tag_scanned", data, context=Context(user_id=home.user))
    # A tag that does nothing here.
    await home.scan(OTHER)
    assert not home.off() and home.log() == [] and "Traceback" not in caplog.text


# ---------------------------------------------------------------------- linking


async def test_the_tags_to_choose_from(home: Home) -> None:
    await home.scan(OTHER)
    await home.link("wake")
    found = {tag["tag"]: tag for tag in (await home.call("tags"))["result"]["tags"]}
    assert found[home.tag] == {"tag": home.tag, "name": "Printer shelf", "scanned": None, "device": home.tv}
    # The name Home Assistant gives a tag without one has its id in it. When it was scanned tells which one it is.
    other = found[home.other]
    assert other["name"] == "" and other["device"] is None
    assert dt_util.parse_datetime(other["scanned"]) == dt_util.utcnow()


async def test_changing_and_removing_a_link(home: Home) -> None:
    assert await home.link("wake") is None and await home.link("off", home.other) is None
    assert await home.link("switch") is None
    assert home.links == [(home.tag, home.tv, "switch"), (home.other, home.tv, "off")]
    assert home.shown() == [
        {"tag": home.tag, "does": "switch", "name": "Printer shelf", "gone": False},
        {"tag": home.other, "does": "off", "name": "", "gone": False},
    ]
    assert home.shown(home.radio) == []
    for tag in (home.tag, home.other, home.other):
        assert (await home.call("tag/unlink", tag=tag))["success"]
    assert CONF_TAGS not in home.od.options and home.shown() == []
    await home.scan()
    assert not home.off()


async def test_what_is_refused(home: Home) -> None:
    await home.link("wake")
    answer = await home.call("tag/link", device_id=home.radio, tag=home.tag, does="wake")
    assert answer["error"]["code"] == TAG_TAKEN
    assert answer["error"]["translation_placeholders"] == {"name": "Lounge Tv"}
    assert await home.link("wake", home.other, home.freezer) == TAG_MUST_STAY_ON
    assert await home.link("wake", "nobody") == TAG_GONE
    # The registry also takes the id of an entity, which has the id of the tag in it.
    entity = er.async_get(home.hass).async_get(home.other).entity_id
    assert await home.link("wake", entity) == TAG_GONE
    # An entity that is no tag.
    sensor = next(e for e in er.async_get(home.hass).entities.values() if e.platform == "fake_tv")
    assert await home.link("wake", sensor.id) == TAG_GONE
    assert await home.link("wake", home.other, "nobody") == "not_found"
    assert await home.link("explode", home.other) == "invalid_format"
    assert home.links == [(home.tag, home.tv, "wake")]


async def test_a_device_has_so_many_tags(home: Home) -> None:
    for number in range(MAX_EACH):
        assert await home.link("wake", await home.new_tag(f"sim-tag-{number}", f"Tag {number}")) is None
    assert await home.link("wake") == TAG_TOO_MANY
    # One it has can still do something else, and another device has its own.
    assert await home.link("off", home.links[0][0]) is None
    assert await home.link("wake", device=home.radio) is None


async def test_options_that_were_edited(home: Home) -> None:
    good = {"tag": home.tag, "device": home.tv, "does": "off"}
    broken = [None, 1, {}, {**good, "does": "x"}, {**good, "does": []}, {**good, "tag": 1}, {**good, "device": None}]
    for listed in (None, {}, "x", broken):
        assert tags.saved({CONF_TAGS: listed}) == []
    assert tags.saved({CONF_TAGS: [*broken, {**good, "more": 1}, {**good, "device": home.radio}]}) == [good]


# ---------------------------------------------------------------------- tags and devices that go


async def test_a_tag_that_is_renamed_or_deleted(home: Home) -> None:
    await home.link("off")
    registry = er.async_get(home.hass)
    entity = registry.async_get_entity_id("tag", "tag", SECRET)
    registry.async_update_entity(entity, new_entity_id="tag.sim_new", name="Cellar")
    await home.hass.async_block_till_done()
    assert home.shown()[0]["name"] == "Cellar"
    await home.scan()
    assert home.off() and home.log() == ["Cellar"]
    await home.manager.async_clear([home.tv])

    # Deleted: the panel is told, the link stays to be seen, and it can be removed.
    assert (await home.call("subscribe"))["success"]
    await home.client.receive_json()
    await home.hass.data["tag"].async_delete_item(SECRET)
    await home.hass.async_block_till_done()
    event = (await home.client.receive_json())["event"]
    gone = {"tag": home.tag, "does": "off", "name": "", "gone": True}
    assert next(one["tags"] for one in event["devices"] if one["id"] == home.tv) == [gone]
    assert [tag["tag"] for tag in (await home.call("tags"))["result"]["tags"]] == [home.other]
    assert await home.link("wake") == TAG_GONE

    # A scan makes the tag again in Home Assistant, under the same entry: the next scan works.
    await home.scan()
    assert not home.off() and home.shown()[0]["gone"] is False
    await home.scan()
    assert home.off()


async def test_the_links_of_a_rule_that_is_deleted_go_and_undo_brings_them_back(home: Home) -> None:
    await home.link("wake")
    await home.link("off", home.other)
    before = home.od.options[CONF_TAGS]
    undo = (await home.call("rule/remove", device_id=home.tv))["result"]["undo"]
    assert CONF_TAGS not in home.od.options
    # One of them does something else by now: that stays.
    assert await home.link("wake", home.other, home.radio) is None
    assert (await home.call("undo", undo=undo))["success"]
    assert home.links == [(home.other, home.radio, "wake"), (home.tag, home.tv, "wake")]
    # Several at once.
    undo = (await home.call("rules/remove", device_id=[home.tv, home.radio]))["result"]["undo"]
    assert CONF_TAGS not in home.od.options
    assert (await home.call("undo", undo=undo))["success"]
    assert len(home.links) == 2 and before[0] in home.od.options[CONF_TAGS]


async def test_a_device_that_must_stay_on_from_now_on_has_no_tag(home: Home) -> None:
    await home.link("wake")
    assert (await home.call("rule/set", device_id=home.tv, rule=MUST))["success"]
    assert CONF_TAGS not in home.od.options
    # Also when somebody wrote one in the file.
    link = {"tag": home.tag, "device": home.tv, "does": "off"}
    home.hass.config_entries.async_update_entry(home.od, options={**home.od.options, CONF_TAGS: [link]})
    await home.hass.async_block_till_done()
    assert home.shown() == []
    await home.scan()
    assert not home.off() and home.manager.overrides == {} and home.log() == []
    # It does not hold the tag either.
    assert await home.link("wake", device=home.radio) is None
    assert home.links == [(home.tag, home.radio, "wake")]


async def test_a_device_of_a_label(home: Home) -> None:
    hass = home.hass
    label = lr.async_get(hass).async_create("Sim Seasonal").label_id
    dr.async_get(hass).async_update_device(home.tv, labels={label})
    assert (await home.call("group/set", label=label, rule=PLUG_OFF))["success"]
    await home.link("off")
    # Without its own rule it has the one of the label, so it is still watched.
    assert (await home.call("rule/remove", device_id=home.tv))["success"]
    assert home.links == [(home.tag, home.tv, "off")]
    undo = (await home.call("group/remove", label=label))["result"]["undo"]
    assert CONF_TAGS not in home.od.options
    assert (await home.call("undo", undo=undo))["success"]
    assert home.links == [(home.tag, home.tv, "off")]
    # It loses the label: nothing is written, and the link does nothing.
    dr.async_get(hass).async_update_device(home.tv, labels=set())
    await hass.async_block_till_done()
    await home.scan()
    assert home.tv not in home.manager.devices and home.links
    assert await home.link("wake", device=home.radio) is None
    assert home.links == [(home.tag, home.radio, "wake")]


async def test_the_options_flow_takes_them_out_too(home: Home) -> None:
    await home.link("wake")
    flows = home.hass.config_entries.options
    flow = await flows.async_init(home.od.entry_id)
    flow = await flows.async_configure(flow["flow_id"], {"next_step_id": "remove_device"})
    await flows.async_configure(flow["flow_id"], {"devices": [home.tv]})
    await home.hass.async_block_till_done()
    assert home.tv not in home.od.options["devices"] and CONF_TAGS not in home.od.options


# ---------------------------------------------------------------------- private


async def test_the_id_of_a_tag_is_nowhere(home: Home, hass_storage: Any, caplog: pytest.LogCaptureFixture) -> None:
    hass = home.hass
    caplog.set_level(logging.DEBUG, "custom_components.off_duty")
    # A name somebody made of the id.
    await hass.data["tag"].async_update_item(SECRET, {"name": f"x {SECRET.upper()} y"})
    await home.link("switch")
    await home.link("wake", home.other)
    user = await hass.auth.async_create_user("Sim Person", group_ids=[GROUP_ID_USER])
    for context in (None, Context(), Context(user_id="gone"), Context(user_id=user.id)):
        await home.scan(context=context)
        await home.scan(OTHER, context=context)
    refused = [(await home.call("tag/link", device_id=home.radio, tag=tag, does="off")) for tag in (home.tag, SECRET)]
    listed = await home.call("tags")
    file = (await home.call("export"))["result"]
    assert CONF_TAGS not in json.dumps(file)
    diagnostics = await async_get_config_entry_diagnostics(hass, home.od)
    assert [link["does"] for link in diagnostics["settings"][CONF_TAGS]] == ["switch", "wake"]
    await hass.config_entries.async_unload(home.od.entry_id)
    await hass.async_block_till_done()
    ours = [record.getMessage() for record in caplog.records if record.name.startswith("custom_components.off_duty")]
    assert any("scanned by somebody who may not" in text for text in ours)
    everything = json.dumps(
        [
            refused,
            listed,
            file,
            diagnostics,
            ours,
            dict(home.od.options),
            {key: value for key, value in hass_storage.items() if key.startswith(DOMAIN)},
            [state.as_dict() for state in hass.states.async_all() if not state.entity_id.startswith("tag.")],
        ],
        default=str,
    ).casefold()
    for secret in (SECRET, OTHER):
        assert secret.casefold() not in everything
    # Nor is the name of a tag, or which entry it is, in the diagnostics.
    assert home.tag not in json.dumps(diagnostics, default=str)


async def test_a_name_that_has_a_short_id_in_it(home: Home) -> None:
    """An id of a few characters is no secret, and the tag would have no name at all."""
    await home.link("wake", await home.new_tag("tv", "TV shelf"))
    assert home.shown()[0]["name"] == "TV shelf"


async def test_a_file_changes_nothing_about_the_tags(home: Home) -> None:
    await home.link("wake")
    file = (await home.call("export"))["result"]
    file["settings"]["boot_delay"] = 45
    answer = await home.call("import/apply", text=json.dumps(file), settings=True)
    assert answer["success"] and home.od.options["boot_delay"] == 45
    assert home.links == [(home.tag, home.tv, "wake")]
    assert (await home.call("undo", undo=answer["result"]["undo"]))["success"]
    assert home.links == [(home.tag, home.tv, "wake")]
    file["settings"][CONF_TAGS] = home.od.options[CONF_TAGS]
    assert not (await home.call("import/check", text=json.dumps(file)))["success"]


# ---------------------------------------------------------------------- an older Off Duty


async def test_version_1_0_1_does_not_mind(home: Home, tmp_path: Path) -> None:
    """The real manager and commands of 1.0.1 with these options. In CI there is no tag of git, so no 1.0.1."""
    package = tmp_path / "old_tags"
    package.mkdir()
    asked = ["git", "archive", "v1.0.1", "custom_components/off_duty"]
    found = subprocess.run(asked, cwd=Path(__file__).parent.parent, capture_output=True, check=False)
    if found.returncode:
        pytest.skip("v1.0.1 is not in this copy of the repository")
    subprocess.run(["tar", "-x", "--strip-components=2", "-C", str(package)], input=found.stdout, check=True)
    sys.path.insert(0, str(tmp_path))
    try:
        old = importlib.import_module("old_tags.manager")
        commands = importlib.import_module("old_tags.websocket")
    finally:
        sys.path.remove(str(tmp_path))
    hass = home.hass
    await home.link("off")
    assert await hass.config_entries.async_unload(home.od.entry_id)
    manager = old.OffDutyManager(hass, home.od)
    await manager.async_start()
    try:
        await home.scan()
        await manager.async_evaluate()
        assert not manager.devices[home.tv].off_duty and not manager.overrides
        hass.states.async_set("switch.plug", "off")
        await manager.async_evaluate()
        assert manager.devices[home.tv].off_duty
        # Saving a setting there keeps the links for when the newer one is back.
        commands._update_options(hass, manager, {"boot_delay": 90})  # noqa: SLF001
        assert home.od.options["boot_delay"] == 90 and home.links == [(home.tag, home.tv, "off")]
    finally:
        await manager.async_stop(restore=False)
