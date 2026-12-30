"""The page "Try it" of the docs site: the real panel with an invented house. docs/assets/try-it/house.js answers it there.

The panel changes and the invented house does not by itself. What fails here says what the house has to learn.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import rules
from custom_components.off_duty.suggestions import rule_for
from custom_components.off_duty.websocket import MODE_FIELDS, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

REPO = Path(__file__).parent.parent
WWW = REPO / "custom_components/off_duty/www"
TRY = REPO / "docs/assets/try-it"
SCRIPTS = ("off-duty-panel.js", "off-duty-bars.js", "off-duty-label.js", "off-duty-correct.js")
PANEL = (WWW / "off-duty-panel.js").read_text(encoding="utf-8")
ZONE = ZoneInfo("Europe/Berlin")
# A Tuesday evening in winter: the office printer and the fountain are off duty.
NOW = datetime(2026, 12, 29, 20, 0, tzinfo=ZONE)

# Icons with a name the panel puts together, so that they are not found in its text.
PUT_TOGETHER = {
    "arrow-down",
    "arrow-up",
    "chevron-left",
    "chevron-right",
    "pin-off-outline",
    "pin-outline",
}
WHAT_TO_DO = """The invented house in docs/assets/try-it/house.js does not answer like the real Off Duty any more.
Only in the real one: add the key there, with the value it has when nobody uses the new part (a device: PLAIN and
deviceShown, the whole: snapshot, a setting: SETTINGS). Only in the invented house: take it out there.
"subscribe" and "changed" are the snapshot, the other words are commands:
"""
# In how many places it does so. See the test.
TOGETHER = 8
# Answers with a name of somebody's own choice for a key: a device, a date, an address.
BY_NAME = {
    "seen",
    "tests",
    "known",
    "others_now",
    "templates",
    "calendars",
    "plugs",
    "pings",
    "rule",
    "now",
    "condition",
}


def _node(tmp_path: Path, script: str, *given: Any, zone: str = "Europe/Berlin") -> Any:
    """What a script answers that has the invented house as `house`, the real class of the panel, and a clock."""
    if (node := shutil.which("node")) is None:
        pytest.skip("needs Node.js")
    (tmp_path / "panel.mjs").write_text(PANEL, encoding="utf-8")
    (tmp_path / "house.mjs").write_text((TRY / "house.js").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "icons.mjs").write_text((TRY / "icons.js").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "given.json").write_text(json.dumps(given), encoding="utf-8")
    (tmp_path / "run.mjs").write_text(
        f"""
import {{ readFileSync }} from "node:fs";
globalThis.HTMLElement = class {{}};
let Panel;
globalThis.customElements = {{ get() {{}}, define: (_, made) => (Panel = made) }};
await import("./panel.mjs");
const {{ CANNOT, createHouse, spansOf }} = await import("./house.mjs");
const {{ ICONS }} = await import("./icons.mjs");
const given = JSON.parse(readFileSync("{tmp_path}/given.json", "utf8"));
const clock = {{ at: {int(NOW.timestamp() * 1000)} }};
// The panel reads the time by itself: without this a rule with times goes by the hour the tests run at.
globalThis.Date = class extends Date {{
  constructor(...from) {{ super(...(from.length ? from : [clock.at])); }}
  static now() {{ return clock.at; }}
}};
const said = [];
const house = createHouse({{ panel: Panel, now: () => clock.at, say: (text) => said.push(text) }});
const ask = (type, data = {{}}) => house.hass.callWS({{ type: `off_duty/${{type}}`, ...data }});
const act = (service, data = {{}}) => house.hass.callService("off_duty", service, data);
const device = (id) => house.snapshot().devices.find((one) => one.id === id);
const later = (seconds) => ((clock.at += seconds * 1000), house.tick());
const refused = (doing) => doing.then(() => null, (err) => err.message);
console.log(JSON.stringify(await (async () => {{ {script} }})()));
""",
        encoding="utf-8",
    )
    done = subprocess.run(
        [node, str(tmp_path / "run.mjs")], capture_output=True, text=True, check=False, env={"TZ": zone}
    )
    assert not done.returncode, done.stderr
    return json.loads(done.stdout)


# ---------------------------------------------------------------- the files


def test_the_panel_there_is_the_one_of_this_version() -> None:
    """Links, never copies: a new language, or a new file the panel loads, needs one as well."""
    wanted = {name: WWW / name for name in SCRIPTS} | {f"i18n/{f.name}": f for f in (WWW / "i18n").glob("*.json")}
    linked = {str(file.relative_to(TRY)): file for file in TRY.rglob("*") if file.is_symlink()}
    assert linked.keys() == wanted.keys()
    for name, file in linked.items():
        assert not file.readlink().is_absolute(), name
        assert file.resolve() == wanted[name].resolve(), name
    loaded = set(re.findall(r"\boff-duty-[a-z]+\.js", PANEL)) - {"off-duty-card.js"}
    assert loaded <= set(SCRIPTS)


def test_every_language_can_be_chosen() -> None:
    listed = re.search(r"const LANGUAGES = (\[.*?\]);", (TRY / "panel.js").read_text(encoding="utf-8"))
    assert listed
    assert sorted(json.loads(listed[1])) == sorted(["en", *(file.stem for file in (WWW / "i18n").glob("*.json"))])


def test_the_page_sends_nothing_and_keeps_nothing() -> None:
    page = (TRY / "panel.html").read_text(encoding="utf-8")
    policy = re.search(r'Content-Security-Policy" content="([^"]*)"', page)
    assert policy
    assert "default-src 'none'" in policy[1]
    assert "connect-src 'self'" in policy[1]
    assert "http" not in policy[1]
    for name in ("panel.js", "house.js"):
        text = (TRY / name).read_text(encoding="utf-8")
        for word in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "setItem", "document.cookie", "indexedDB"):
            assert word not in text, f"{name}: {word}"
    for address in re.findall(r'(?:src|href)="([^"]*)"', page):
        assert "//" not in address


def test_every_icon_of_the_panel_is_there(tmp_path: Path) -> None:
    known = set(_node(tmp_path, "return Object.keys(ICONS);"))
    house = (TRY / "house.js").read_text(encoding="utf-8")
    used = {
        name
        for text in [house, *((WWW / one).read_text() for one in SCRIPTS)]
        for name in re.findall(r"\bmdi:([a-z][a-z0-9-]*[a-z0-9])(?![a-z0-9-]*\$)", text)
    }
    assert used
    assert (used | PUT_TOGETHER) - known == set(), "add these to docs/assets/try-it/icons.js"
    # A name put together that is new: see which icons it can be, and add those to PUT_TOGETHER.
    assert len(re.findall(r"mdi:[a-z-]*\$\{", PANEL)) == TOGETHER


# ---------------------------------------------------------------- the commands


async def test_the_house_knows_every_command(hass: HomeAssistant, tmp_path: Path) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    await add_off_duty(hass, {})
    real = {name for name in hass.data[websocket_api.DOMAIN] if name.startswith("off_duty/")}
    known, actions, cannot = _node(tmp_path, "return [house.commands, house.actions, CANNOT];")
    ours = {name for name in known if name.startswith("off_duty/")}
    assert real - ours == set(), (
        "New commands. In docs/assets/try-it/house.js, give each an answer in ANSWERS (or in FOLLOWED, for one that is "
        "subscribed to), or a line in CANNOT that ends the sentence 'This is a demo: ...'"
    )
    assert ours - real == set(), (
        "Commands Off Duty does not have any more: take them out of docs/assets/try-it/house.js"
    )
    # What the panel asks Home Assistant itself.
    others = set(re.findall(r'type: "((?!off_duty/)[a-z_]+/[a-z_/]+)"', PANEL))
    assert others == {name for name in known if not name.startswith("off_duty/")}
    services = set(re.findall(r'callService\("off_duty", "(\w+)"', PANEL)) | set(
        re.findall(r'\bservice\("(\w+)"', PANEL)
    )
    assert services
    assert services <= set(actions)
    assert set(actions) <= set(hass.services.async_services()["off_duty"])
    assert set(cannot) <= set(known)


# ---------------------------------------------------------------- what the answers look like


def _kind(value: Any) -> str:
    return {bool: "bool", int: "number", float: "number", str: "text", list: "list", dict: "names"}[type(value)]


def _differences(real: Any, ours: Any, at: str = "") -> list[str]:
    """Where two answers are not of the same shape. What is empty on one side says nothing."""
    if real is None or ours is None:
        return []
    if _kind(real) != _kind(ours):
        return [f"{at}: {_kind(real)}, and here {_kind(ours)}"]
    if isinstance(real, list):
        # A list of things: all that any of them has.
        if not all(isinstance(one, dict) for one in [*real, *ours]):
            pairs = (
                zip(real, ours, strict=False)
                if at.endswith("]")
                else [(one, two) for one in real[:1] for two in ours[:1]]
            )
            return [line for one, two in pairs for line in _differences(one, two, f"{at}[]")]
        merged: list[dict[str, Any]] = [{}, {}]
        for all_of_it, things in zip(merged, (real, ours), strict=True):
            for thing in things:
                for key, value in thing.items():
                    if all_of_it.get(key) in (None, [], {}):
                        all_of_it[key] = value
        return _differences(*merged, f"{at}[]") if real and ours else []
    if not isinstance(real, dict) or at.rsplit(".", 1)[-1] in BY_NAME:
        return []
    missing = [f"{at}.{key}: only in the real one" for key in real.keys() - ours.keys()]
    strange = [f"{at}.{key}: only in the invented house" for key in ours.keys() - real.keys()]
    return [
        *missing,
        *strange,
        *(line for key in real.keys() & ours.keys() for line in _differences(real[key], ours[key], f"{at}.{key}")),
    ]


async def _ask(hass_ws_client: Any, hass: HomeAssistant, command: str, **data: Any) -> Any:
    # A token of this moment: the test moves the clock.
    user = next(user for user in await hass.auth.async_get_users() if user.refresh_tokens and not user.system_generated)
    token = hass.auth.async_create_access_token(next(iter(user.refresh_tokens.values())))
    client = await hass_ws_client(hass, token)
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    answer = await client.receive_json()
    assert answer["success"], (command, answer)
    if command in ("subscribe", "why"):
        answer = (await client.receive_json())["event"]
        await client.close()
        return answer
    await client.close()
    return answer["result"]


async def test_the_answers_have_the_shape_of_the_real_ones(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory, tmp_path: Path
) -> None:
    """The house once more, in the real Off Duty. Every key is on both sides, with a value of the same kind."""
    ours = _node(
        tmp_path,
        """
      const answers = { subscribe: house.snapshot() };
      const all = [["log"], ["coming"], ["leaving"], ["timeline"], ["timeline/long", { span: "month" }], ["groups"], ["users"],
        ["uptime/months", { device_id: "freezer" }], ["diary", { device_id: "freezer" }], ["device", { device_id: "tv" }],
        ["apps", { device_id: "tv" }], ["preview", { rule: { rule: "times", start: "23:00", end: "07:00" } }]];
      for (const [type, data] of all) answers[type] = await ask(type, data);
      answers.why = await new Promise((go) => house.hass.connection.subscribeMessage(go, { type: "off_duty/why", device_id: "printer3d" }));
      // The dialogs of the panel that change something.
      await act("set", { device_id: ["guests"] });
      await ask("pause", { minutes: 60 });
      answers.changed = house.snapshot();
      return answers;
    """,
    )
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(NOW - timedelta(days=1))
    install_fake(hass)
    snapshot = ours["subscribe"]
    ids = {}
    leak = None
    for one in snapshot["devices"]:
        made = await add_fake_entry(hass, [one["id"]])
        if one["id"] == "leak":
            leak = made
        ids[one["id"]] = device_id(hass, one["id"])
    await add_fake_entry(hass, ["loose"])
    battery = er.async_get(hass).async_get_or_create(
        "sensor",
        "fake_tv",
        "leak_battery",
        config_entry=leak,
        device_id=ids["leak"],
        original_device_class="battery",
        unit_of_measurement="%",
    )
    hass.states.async_set(battery.entity_id, "14", {"device_class": "battery", "unit_of_measurement": "%"})
    room = ar.async_get(hass).async_get_or_create("Bedroom")
    dr.async_get(hass).async_update_device(device_id(hass, "loose"), area_id=room.id)

    def real(value: Any) -> Any:
        text = json.dumps(value)
        for name, number in ids.items():
            text = text.replace(f'"device": "{name}"', f'"device": "{number}"')
        return json.loads(text)

    for plug in ("tv", "printer", "bedroom", "freezer"):
        hass.states.async_set(f"switch.{plug}_plug", "on")
    hass.states.async_set("person.alex", "home")
    devices = {ids[one["id"]]: RULE_SCHEMA(real(one["rule"])) for one in snapshot["devices"]}
    entry = await add_off_duty(
        hass,
        devices,
        modes=[
            {
                key: [ids[one] for one in value] if key == "devices" else value
                for key, value in mode.items()
                if key in ("id", "name", "icon", "does", "devices")
            }
            for mode in snapshot["modes"]
        ],
    )
    # The freezer has an outage behind it, and the TV is off.
    hass.states.async_set("sensor.freezer", "unavailable")
    for minutes in (1, 10, 60):
        freezer.tick(timedelta(minutes=minutes))
        async_fire_time_changed(hass)
        await evaluate(hass, entry)
    hass.states.async_set("sensor.freezer", "4")
    hass.states.async_set("switch.tv_plug", "off")
    freezer.move_to(NOW)
    await evaluate(hass, entry)
    answers = {"subscribe": await _ask(hass_ws_client, hass, "subscribe")}
    for command, data in (
        ("log", {}),
        ("coming", {}),
        ("leaving", {}),
        ("timeline", {}),
        ("timeline/long", {"span": "month"}),
        ("groups", {}),
        ("users", {}),
        ("uptime/months", {"device_id": ids["freezer"]}),
        ("diary", {"device_id": ids["freezer"]}),
        ("device", {"device_id": ids["tv"]}),
        ("apps", {"device_id": ids["tv"]}),
        ("preview", {"rule": {"rule": "times", "start": "23:00", "end": "07:00"}}),
        ("why", {"device_id": ids["printer3d"]}),
    ):
        answers[command] = await _ask(hass_ws_client, hass, command, **data)
    await hass.services.async_call("off_duty", "set", {"device_id": [ids["guests"]]}, blocking=True)
    await _ask(hass_ws_client, hass, "pause", minutes=60)
    answers["changed"] = await _ask(hass_ws_client, hass, "subscribe")
    assert answers["diary"], "the freezer has an outage"
    found = [line for command, answer in answers.items() for line in _differences(answer, ours[command], command)]
    assert not found, WHAT_TO_DO + "\n".join(found)


# ---------------------------------------------------------------- what the house does


def test_the_rules_are_rules_of_off_duty(tmp_path: Path) -> None:
    """Those the house starts with, and those it suggests: as the editor of the panel would send them."""
    snapshot, accepted = _node(
        tmp_path,
        """
      const before = house.snapshot();
      await ask("suggestions/accept", { device_id: before.suggestions.items.map((one) => one.id) });
      return [before, Object.fromEntries(house.snapshot().devices.map((one) => [one.id, one.rule]))];
    """,
    )
    offered = snapshot["suggestions"]["items"]
    assert offered
    for one in offered:
        assert RULE_SCHEMA(accepted[one["id"]])
    # What is suggested with a plug is the rule the real Off Duty makes of it.
    plugs = [one for one in offered if one["kind"] == "plug"]
    assert plugs
    for one in plugs:
        assert rule_for(one) == accepted[one["id"]]
    modes = snapshot["modes"]
    assert modes
    schema = vol.Schema({**MODE_FIELDS}, extra=vol.REMOVE_EXTRA)
    for one in modes:
        assert schema(one)
        assert f'"{one["icon"]}": N(' in PANEL
    kinds = set()
    for one in [*snapshot["devices"], *snapshot["groups"]]:
        assert RULE_SCHEMA(one["rule"])
        kinds.add(one["rule"]["rule"])
    assert len(kinds) >= 6, "different kinds of rules"


@pytest.mark.parametrize("zone", ["Europe/Berlin", "America/New_York", "Asia/Kolkata", "Australia/Lord_Howe"])
def test_its_hours_are_those_of_off_duty(tmp_path: Path, zone: str) -> None:
    """The bars of the timeline and the past are worked out in the page. The hours are the ones rules.py gives."""
    every = [
        {"rule": "times", "start": "23:00", "end": "07:00"},
        {"rule": "times", "start": "09:30", "end": "17:00", "days": ["mon", "wed", "sun"]},
        {
            "rule": "times",
            "start": "08:00",
            "end": "17:00",
            "days": ["mon", "tue", "wed", "thu", "fri"],
            "on_duty": True,
        },
        {"rule": "dates", "start": "11-01", "end": "03-31"},
        {"rule": "dates", "start": "06-01", "end": "08-31"},
    ]
    here = ZoneInfo(zone)
    # Over both changes of the clocks.
    for begin in (datetime(2026, 10, 1, 12, tzinfo=here), datetime(2027, 3, 1, 12, tzinfo=here)):
        end = begin + timedelta(days=45)
        spans = _node(
            tmp_path,
            "return given[0].map((rule) => spansOf(rule, given[1], given[2]));",
            every,
            begin.timestamp() * 1000,
            end.timestamp() * 1000,
            zone=zone,
        )
        for rule, ours in zip(every, spans, strict=True):
            real = rules.windows(rule, dt_util.as_utc(begin), dt_util.as_utc(end), here)
            assert real is not None
            clipped = sorted((max(a / 1000, begin.timestamp()), min(b / 1000, end.timestamp())) for a, b in ours)
            joined: list[list[float]] = []
            for one, two in clipped:
                if joined and one <= joined[-1][1]:
                    joined[-1][1] = max(two, joined[-1][1])
                else:
                    joined.append([one, two])
            assert joined == [[max(a, begin).timestamp(), min(b, end).timestamp()] for a, b in real[0]], (rule, begin)


def test_what_it_writes_can_be_read_by_the_panel(tmp_path: Path) -> None:
    """Its reasons and its log are translated by the patterns of the panel, as the real ones are."""
    log, devices = _node(tmp_path, "return [await ask('log'), house.snapshot().devices];")
    actions = re.search(r"\nconst ACTIONS = \{(.*?)\n\};", PANEL, re.S)
    reasons = re.search(r"\nconst REASONS = \[(.*?)\n\];", PANEL, re.S)
    assert actions
    assert reasons
    known = [re.sub(r"\\\{\w+\\\}", ".+", re.escape(text)) for text in re.findall(r'"((?:[^"\\]|\\.)*)"', reasons[1])]
    assert log
    for line in log:
        assert re.search(rf"\b{line['action']}:", actions[1]), line
        assert any(re.fullmatch(one, line["reason"]) for one in known), line
    for one in devices:
        assert not one["off_duty"] or any(re.fullmatch(text, one["reason"]) for text in known), one["reason"]


def test_the_house_is_alive(tmp_path: Path) -> None:
    """What somebody tries there: a plug, the freezer, a rule and Undo, holiday mode and pause."""
    seen = _node(
        tmp_path,
        """
      const seen = {};
      const names = () => house.snapshot().devices.filter((one) => one.off_duty).map((one) => one.id);
      seen.off = names();
      house.flip("switch.tv_plug");
      seen.waking = device("tv").setup_at;
      seen.back = names();
      later(30);
      seen.there = [device("tv").setup_at, device("tv").unloaded];
      seen.freezer = device("freezer").switched_off;
      await house.hass.callService("homeassistant", "turn_on", { entity_id: "switch.freezer_plug" });
      seen.freezer_on = device("freezer").switched_off;
      const { undo } = await ask("rule/remove", { device_id: "guests" });
      seen.removed = Boolean(device("guests"));
      await ask("undo", { undo });
      seen.undone = device("guests").rule;
      await ask("rule/set", { device_id: "lamp", rule: { rule: "plug_off", entity: "switch.radio_plug" } });
      seen.added = device("lamp").rule;
      // Nothing is known of the time before it was watched.
      const bars = (await ask("timeline")).devices.find((one) => one.id === "lamp");
      const long = (await ask("timeline/long", { span: "month" })).devices.find((one) => one.id === "lamp");
      seen.unknown = [bars.segs[0], bars.known, long.known, long.bars.filter(Boolean).length];
      await ask("rule/set", { device_id: "radio", rule: { rule: "must_stay_on" } });
      seen.radio = device("radio").uptime;
      seen.months = (await ask("uptime/months", { device_id: "radio" })).months;
      await act("start_holiday");
      seen.holiday = house.snapshot().holiday.devices.length;
      await act("end_holiday");
      seen.after = house.snapshot().holiday.devices.length;
      await act("wake", { device_id: ["fountain"] });
      seen.woken = [device("fountain").woken, device("fountain").off_duty];
      const [mode] = house.snapshot().modes;
      await ask("mode/turn", { mode: mode.id, on: true });
      seen.mode = [mode.devices, names()];
      seen.because = device("bedtv").reason;
      await ask("mode/turn", { mode: mode.id, on: false });
      await ask("pause", { minutes: 5 });
      seen.paused = names();
      later(301);
      seen.over = house.snapshot().pause.on;
      seen.newest = (await ask("log"))[0].at;
      return seen;
    """,
    )
    assert {"tv", "soundbar", "printer", "fountain"} <= set(seen["off"])
    assert seen["waking"]
    assert not {"tv", "soundbar"} & set(seen["back"])
    assert seen["there"] == [None, False]
    assert (seen["freezer"], seen["freezer_on"]) == (True, False)
    assert (seen["removed"], seen["undone"]) == (False, {"rule": "manual"})
    assert seen["added"]["entity"] == "switch.radio_plug"
    assert seen["unknown"] == [[0, 0], 0, 0, 0]
    assert (seen["radio"]["percent"], seen["radio"]["since"]) == (None, seen["radio"]["today"])
    assert [(month["month"], month["percent"]) for month in seen["months"]] == [("2026-12", None)]
    assert seen["holiday"] > 5
    assert seen["after"] == 0
    assert seen["woken"] == [True, False]
    members, off = seen["mode"]
    assert set(members) <= set(off)
    assert seen["because"] == "The mode Holiday flat is on"
    assert seen["paused"] == []
    assert seen["over"] is False


def test_what_it_cannot_do_says_that_this_is_a_demo(tmp_path: Path) -> None:
    answers = _node(
        tmp_path,
        """
      const answers = {};
      for (const type of Object.keys(CANNOT)) answers[type] = await refused(house.hass.callWS({ type }));
      answers.template = await refused(ask("rule/set", { device_id: "lamp", rule: { rule: "template", template: "{{ 1 }}" } }));
      answers.new = await refused(ask("something/new"));
      return answers;
    """,
    )
    assert len(answers) > 20
    assert all((text or "").startswith("This is a demo: ") for text in answers.values()), answers
