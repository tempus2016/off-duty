"""The dashboard card: every page loads it once, and the holiday switch it shows."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.off_duty import WAKE_SCHEMA
from custom_components.off_duty.const import DOMAIN, PANEL_STATIC_URL
from custom_components.off_duty.panel import _digest
from custom_components.off_duty.uptime import OUTAGE_SECONDS

from .conftest import add_off_duty
from .test_holiday_auto import AWAY, House, _away_house, _everybody
from .test_readers import ANYBODY, READ
from .test_stay_on import Freezer
from .test_wake_button_switch import BY_HAND, PLUG_OFF, SENSOR, _tv

ROOT = Path(__file__).parents[1] / "custom_components/off_duty"
CARD = (ROOT / "www/off-duty-card.js").read_text(encoding="utf-8")
PANEL = (ROOT / "www/off-duty-panel.js").read_text(encoding="utf-8")
BARS = (ROOT / "www/off-duty-bars.js").read_text(encoding="utf-8")
WRAP_EDITOR = (ROOT / "www/off-duty-wrap-editor.js").read_text(encoding="utf-8")
WRAP = CARD[CARD.index("/* What the wrapper does") : CARD.index("// Home Assistant loads this file once.")]
TILE = CARD[CARD.index("/* The lengths a tile offers.") : CARD.index("/* How far back the bars of a timeline go. */")]
HOLIDAY = "switch.off_duty_holiday"
STRING = r'"((?:[^"\\]|\\.)*)"'


def _card_urls(hass: HomeAssistant) -> list[str]:
    return [url for url in hass.data[frontend.DATA_EXTRA_MODULE_URL].urls if "off-duty-card.js" in url]


# ---------------------------------------------------------------------- every page loads the card


async def test_every_page_loads_the_card_once(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    (url,) = _card_urls(hass)
    version = json.loads((ROOT / "manifest.json").read_text())["version"]
    # The version of Off Duty and a hash of the file: an update is not taken from a cache.
    assert re.fullmatch(rf"{PANEL_STATIC_URL}/off-duty-card\.js\?v={re.escape(version)}-[0-9a-f]{{10}}", url)

    changes: list[Any] = []
    hass.data[frontend.DATA_EXTRA_MODULE_URL]._on_change = lambda *change: changes.append(change)
    # Every change of the options reloads Off Duty.
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _card_urls(hass) == [url]
    assert changes == [], "an open page is not told to load it again"


async def test_the_card_is_served(hass: HomeAssistant, hass_client: Any) -> None:
    await add_off_duty(hass, {})
    client = await hass_client()
    (url,) = _card_urls(hass)
    answer = await client.get(url)
    assert answer.status == 200
    assert "customElements.define" in await answer.text()
    # Its texts are the panel's, in the same files.
    assert (await client.get(f"{PANEL_STATIC_URL}/i18n/de.json")).status == 200


async def test_the_card_goes_when_off_duty_is_disabled_or_removed(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    assert len(_card_urls(hass)) == 1
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _card_urls(hass) == []
    await hass.config_entries.async_set_disabled_by(od.entry_id, None)
    await hass.async_block_till_done()
    assert len(_card_urls(hass)) == 1
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert _card_urls(hass) == []


# ---------------------------------------------------------------------- the script


def test_the_card_translates_only_reasons_the_panel_knows() -> None:
    """The card repeats the reasons a device can be off duty for; their translations are the panel's."""
    card = set(
        re.findall(rf"^  N\({STRING}\),$", CARD[CARD.index("const REASONS = [") : CARD.index("const VALUES = {")], re.M)
    )
    panel = set(
        re.findall(
            rf"^  N\({STRING}\),$", PANEL[PANEL.index("const REASONS = [") : PANEL.index("const VALUES = {")], re.M
        )
    )
    assert len(card) > 15 and card <= panel
    # Everything a rule, a hand or a holiday can give as the reason of a device that is off duty.
    for reason in ("Its plug is off ({entity})", "Between {start} and {end}", "Set by hand", "On holiday until {date}"):
        assert reason in card


def test_the_card_asks_nothing_only_an_administrator_may_ask() -> None:
    """Dashboards are for everybody: states and ordinary actions. Only the timeline is asked for, as in the panel.

    And the two commands every user has: whether they ask for a wake instead of waking, and the request itself.
    """
    first, timeline = CARD.split("/* How far back the bars of a timeline go. */")
    assert set(re.findall(r'"(off_duty/[\w/]+)"', first)) == {"off_duty/ask", "off_duty/ask/subscribe"} == ANYBODY
    assert first.count("callWS") == 1 and first.count("subscribeMessage") == 1 and "sendMessagePromise" not in CARD
    assert set(re.findall(r'"(off_duty/[\w/]+)"', timeline)) == {"off_duty/timeline", "off_duty/timeline/long"} <= READ
    assert timeline.count("callWS") == 1 and "callWS" not in BARS and "off_duty/" not in BARS
    assert set(re.findall(r'callService\("(\w+)", "(\w+)"', CARD)) == {
        ("button", "press"),
        ("switch", "turn_on"),
        ("switch", "turn_off"),
        # From a tile. Home Assistant refuses the second one to whoever may not control Off Duty.
        ("off_duty", "wake"),
        ("off_duty", "clear"),
    }


def test_the_card_uses_only_public_elements_of_home_assistant() -> None:
    assert set(re.findall(r"<((?:ha|hui|mwc|paper)-[\w-]+)", CARD)) == {"ha-card", "ha-icon"}
    # Colours come from the theme.
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b(?![^\n]*\*/)", re.sub(r"&#39;", "", CARD))


def test_all_cards_are_there_and_the_first_one_has_its_name() -> None:
    assert re.findall(r'customElements\.define\("([\w-]+)"', CARD) == [
        "off-duty-card",
        "off-duty-must-stay-on-card",
        "off-duty-timeline-card",
        "off-duty-wrap",
        "off-duty-wake",
    ]
    assert re.findall(r'^    type: "([\w-]+)",$', CARD, re.M) == [
        "off-duty-card",
        "off-duty-must-stay-on-card",
        "off-duty-timeline-card",
        "off-duty-wrap",
    ]


def test_the_card_draws_its_days_by_the_rule_of_the_panel() -> None:
    """What the card reads, the sensor gives (tests/test_uptime.py), and a red day in both is the same day."""
    assert 'const kind = !known ? "n" : outages || down >= 60 ? "b" : "";' in PANEL
    assert OUTAGE_SECONDS == 60


def test_the_timeline_is_drawn_by_one_file_for_the_panel_and_the_card() -> None:
    for script in (CARD, PANEL):
        # With the address of the script itself, so that an update brings a new one. And not with every page.
        assert script.count("drawingLoad ??= import(new URL(`off-duty-bars.js${from.search}${again}`, from))") == 1
        assert not re.search(r"^import ", script, re.M)
        used = set(re.findall(r"\bdrawing\.(\w+)", script))
        assert used == {"STYLE", "withBars", "weekBars", "longBars"}
        for name in used:
            assert re.search(rf"^export (?:const|function) {name}\b", BARS, re.M)
    # The lines of the style that the panel needs before it, for the bars of a suggestion.
    for line in BARS[BARS.index("export const STYLE = `\n") :].split("\n")[1:4]:
        assert line.startswith(".lane") and line in PANEL


def test_another_way_to_draw_the_timeline_gives_new_addresses(tmp_path: Path) -> None:
    """The file has the address of who loads it, so that one has to change too."""
    later = ("off-duty-bars.js", "off-duty-wrap-editor.js", "off-duty-label.js", "off-duty-correct.js")
    for name in ("off-duty-panel.js", "off-duty-card.js", *later):
        (tmp_path / name).write_text(name)
    scripts = [tmp_path / "off-duty-panel.js", tmp_path / "off-duty-card.js"]
    seen = {_digest(script) for script in scripts}
    for name in later:
        (tmp_path / name).write_text("new")
        after = {_digest(script) for script in scripts}
        assert not seen & after
        seen |= after


@pytest.mark.parametrize(
    "name", ["off-duty-bars.js", "off-duty-wrap-editor.js", "off-duty-label.js", "off-duty-correct.js"]
)
async def test_what_the_card_loads_later_is_served(hass: HomeAssistant, hass_client: Any, name: str) -> None:
    await add_off_duty(hass, {})
    answer = await (await hass_client()).get(f"{PANEL_STATIC_URL}/{name}?v=1")
    assert answer.status == 200
    # A browser refuses a module that is served as something else.
    assert answer.content_type in ("text/javascript", "application/javascript")


# ---------------------------------------------------------------------- the card that holds another one


def test_the_wrapper_reads_states_only() -> None:
    """It is for everybody who can open the dashboard, and presses nothing."""
    for script in (WRAP, WRAP_EDITOR):
        assert not re.search(r"callWS|callService|callApi|connection\b|fetch\(", script)
    # What a state says is written as text, never as HTML.
    assert "line.textContent = text;" in WRAP
    assert re.findall(r"innerHTML = `(.*?)`;", WRAP) == ["<style>${WRAP_STYLE}</style><slot></slot><p hidden></p>"]
    assert re.findall(r"\$\{([^}]*)\}", re.search(r"innerHTML = `(.*?)`;", WRAP_EDITOR)[1]) == ["STYLE"]


def test_the_editor_of_the_wrapper_comes_when_it_is_opened() -> None:
    """The card is on every page, its editor is not. With the address of the script, so that an update brings a new one."""
    assert WRAP.count("import(new URL(`off-duty-wrap-editor.js${from.search}`, from))") == 1
    assert "off-duty-wrap-editor.js" not in CARD.replace(WRAP, "")
    assert "export const createEditor = " in WRAP_EDITOR


async def test_what_the_wrapper_goes_by(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The rules that say a sensor is of a device that must stay on, and what is with one that is off duty."""
    assert '!["must_stay_on", "maintenance"].includes(attributes.rule)' in CARD
    cold = Freezer(hass, freezer)
    await cold.start()
    mine = [s for s in hass.states.async_all("binary_sensor") if "device_id" in s.attributes]
    assert {s.attributes["rule"] for s in mine} == {"must_stay_on", "maintenance"}


async def test_the_sensor_of_a_device_that_is_off_duty_has_all_the_wrapper_says(hass: HomeAssistant) -> None:
    await _tv(hass, {**PLUG_OFF}, plug="off")
    state = hass.states.get(SENSOR)
    assert state.state == "on" and state.attributes["rule"] not in ("must_stay_on", "maintenance")
    assert {"device_id", "reason", "since", "not_back", "included_devices"} <= set(state.attributes)
    assert state.attributes["not_back"] is False


# ---------------------------------------------------------------------- the buttons on a tile


def test_the_buttons_on_a_tile_are_a_feature_of_home_assistant() -> None:
    assert re.search(r'^const FEATURE = \{\n  type: "off-duty-wake",', CARD, re.M)
    assert "window.customCardFeatures.push(FEATURE);" in CARD
    # What the editor of a tile adds has to say which feature it is.
    assert 'return { type: "custom:off-duty-wake", lengths: LENGTHS };' in TILE
    # Everything it puts on the page as HTML goes through esc(): texts, and names from the states.
    html = [line for line in TILE.splitlines() if re.search(r"return `<|\? `<", line)]
    assert len(html) == 2
    for line in html:
        for part in re.findall(r"\$\{((?:[^{}]|\{[^{}]*\})*)\}", line):
            assert part.startswith(("esc(", "back ?", "this._running ?")), part


async def test_the_lengths_of_a_tile_are_the_ones_of_the_action(hass: HomeAssistant) -> None:
    offered = json.loads(re.search(r"^const LENGTHS_OFFERED = (\[.*\]);$", CARD, re.M)[1])
    first = json.loads(re.search(r"^const LENGTHS = (\[.*\]);$", CARD, re.M)[1])
    assert set(first) <= set(offered) and offered[0] == "rule"
    for minutes in (1, *map(int, offered[1:]), 1440):
        WAKE_SCHEMA({"device_id": ["x"], "minutes": minutes})
    for minutes in (0, 1441):
        with pytest.raises(vol.Invalid):
            WAKE_SCHEMA({"device_id": ["x"], "minutes": minutes})
    assert "one >= 1 && one <= 1440" in TILE


async def _act(hass: HomeAssistant, service: str, context: Context | None = None, **data: Any) -> dict[str, Any]:
    await hass.services.async_call(DOMAIN, service, data, blocking=True, context=context)
    await hass.async_block_till_done()
    return dict(hass.states.get(SENSOR).attributes)


async def test_the_sensor_says_that_a_device_is_only_on_duty_because_it_was_woken(hass: HomeAssistant) -> None:
    """The tile has a way back for that, also without an end, and says nothing about one its rule has on duty."""
    _, od, state = await _tv(hass, {**PLUG_OFF}, plug="off")
    device = [state.device_id]
    assert hass.states.get(SENSOR).attributes["woken"] is False, "off duty"

    about = await _act(hass, "wake", device_id=device)
    assert (hass.states.get(SENSOR).state, about["woken"], about["woken_until"]) == ("off", True, None)
    about = await _act(hass, "clear", device_id=device)
    assert (hass.states.get(SENSOR).state, about["woken"]) == ("on", False)

    about = await _act(hass, "wake", device_id=device, minutes=30)
    assert about["woken"] is True and about["woken_until"]
    hass.states.async_set("switch.plug", "on")
    await hass.async_block_till_done()
    await od.runtime_data.async_evaluate()
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).attributes["woken"] is False, "its rule has it on duty"


async def test_a_wake_for_a_while_that_pauses_something_can_be_told(hass: HomeAssistant) -> None:
    """The action that ends a wake would end a holiday and what was set by hand too: the tile must not offer it then."""
    _, _, state = await _tv(hass, {**PLUG_OFF})
    device = [state.device_id]
    await _act(hass, "set", device_id=device)
    about = await _act(hass, "wake", device_id=device, minutes=30)
    assert about["woken"] and about["woken_until"] and hass.states.get(BY_HAND).state == "on"
    await _act(hass, "clear", device_id=device)
    assert hass.states.get(BY_HAND).state == "off" and hass.states.get(SENSOR).state == "off"

    await _act(hass, "start_holiday", device_id=device)
    about = await _act(hass, "wake", device_id=device, minutes=30)
    assert about["woken"] and hass.states.get(BY_HAND).state == "off"
    assert hass.states.get(HOLIDAY).attributes["devices"] == device


async def test_everybody_may_wake_from_a_tile_and_not_everybody_may_end_it(
    hass: HomeAssistant, hass_read_only_user: MockUser
) -> None:
    _, od, state = await _tv(hass, {**PLUG_OFF}, plug="off")
    hass.config_entries.async_update_entry(od, options={**od.options, "admins_control": True})
    await hass.async_block_till_done()
    assert hass.states.get(HOLIDAY).attributes["admins_only"] is True
    context = Context(user_id=hass_read_only_user.id)
    about = await _act(hass, "wake", context, device_id=[state.device_id], minutes=30)
    assert about["woken"] is True
    with pytest.raises(ServiceValidationError) as error:
        await _act(hass, "clear", context, device_id=[state.device_id])
    assert error.value.translation_key == "admins_only"
    assert hass.states.get(SENSOR).attributes["woken"] is True


async def test_a_wake_from_a_tile_is_refused_to_who_has_to_ask(
    hass: HomeAssistant, hass_read_only_user: MockUser
) -> None:
    """The tile shows what the sensor says, so a refusal has to leave that as it was."""
    _, od, state = await _tv(hass, {**PLUG_OFF}, plug="off")
    hass.config_entries.async_update_entry(od, options={**od.options, "admins_control": True, "ask_to_wake": True})
    await hass.async_block_till_done()
    before = hass.states.get(SENSOR)
    context = Context(user_id=hass_read_only_user.id)
    for more in ({}, {"minutes": 30}):
        with pytest.raises(ServiceValidationError) as error:
            await _act(hass, "wake", context, device_id=[state.device_id], **more)
        assert error.value.translation_key == "ask_to_wake"
    after = hass.states.get(SENSOR)
    assert (after.state, after.attributes) == (before.state, before.attributes)
    assert after.state == "on" and after.attributes["woken"] is False


# ---------------------------------------------------------------------- what the card reads from the sensors


async def test_the_sensor_says_when_a_waking_device_is_set_up(hass: HomeAssistant) -> None:
    """The card works from states alone, so the boot delay is in the sensor."""
    _, od, _ = await _tv(hass, {**PLUG_OFF, "boot_delay": 60}, plug="off")
    about = hass.states.get(SENSOR).attributes
    assert (hass.states.get(SENSOR).state, about["unloaded"], about["setup_at"]) == ("on", True, None)
    hass.states.async_set("switch.plug", "on")
    await hass.async_block_till_done()
    await od.runtime_data.async_evaluate()
    await hass.async_block_till_done()
    state = hass.states.get(SENSOR)
    assert (state.state, state.attributes["unloaded"]) == ("off", True)
    wait = dt_util.parse_datetime(state.attributes["setup_at"]) - dt_util.utcnow()
    assert timedelta(seconds=50) < wait <= timedelta(seconds=60)


async def test_the_sensor_says_since_when_a_must_stay_on_device_is_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    cold = Freezer(hass, freezer)
    await cold.start()
    sensor = next(s.entity_id for s in hass.states.async_all("binary_sensor") if s.entity_id.endswith("missing"))
    assert hass.states.get(sensor).attributes["off_since"] is None
    await cold.plug("off", 1)
    await cold.wait(310)
    about = hass.states.get(sensor).attributes
    assert (hass.states.get(sensor).state, about["switched_off"]) == ("on", True)
    assert timedelta(minutes=5) < dt_util.utcnow() - dt_util.parse_datetime(about["off_since"]) < timedelta(minutes=6)
    await cold.plug("on")
    assert hass.states.get(sensor).attributes["off_since"] is None


# ---------------------------------------------------------------------- the holiday switch


async def _turn(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": HOLIDAY}, blocking=True)
    await hass.async_block_till_done()


def _switch(hass: HomeAssistant) -> Any:
    return hass.states.get(HOLIDAY)


async def test_the_switch_starts_nothing_before_somebody_chose(hass: HomeAssistant) -> None:
    house = await House(hass).build()
    assert _switch(hass).state == "off"
    assert _switch(hass).attributes["chosen"] == 0
    with pytest.raises(ServiceValidationError) as error:
        await _turn(hass, True)
    assert error.value.translation_key == "no_holiday_choice"
    assert house.off() == set() and _switch(hass).state == "off"


async def test_the_switch_starts_a_holiday_for_the_last_choice_and_ends_it(hass: HomeAssistant) -> None:
    house = await House(hass).build()
    await house.call("start_holiday", device_id=[house.tv])
    await house.call("end_holiday")
    assert (_switch(hass).state, _switch(hass).attributes["chosen"]) == ("off", 1)

    await _turn(hass, True)
    assert house.off() == {house.tv}, "the radio was not chosen, the freezer must stay on"
    assert house.manager.devices[house.tv].reason == "On holiday"
    state = _switch(hass)
    assert state.state == "on"
    assert state.attributes["devices"] == [house.tv]
    assert (state.attributes["until"], state.attributes["by"]) == (None, None)

    await _turn(hass, False)
    assert house.off() == set() and _switch(hass).state == "off"
    assert _switch(hass).attributes["devices"] == []
    assert house.manager.holiday_devices == [house.tv], "the choice is kept for next time"


async def test_the_switch_never_takes_a_device_that_must_stay_on(hass: HomeAssistant) -> None:
    house = await House(hass).build()
    # A device that was chosen and got the rule "must stay on" later.
    house.manager.remember_holiday_devices([house.tv, house.freezer, "gone"])
    await hass.async_block_till_done()
    assert _switch(hass).attributes["chosen"] == 1
    await _turn(hass, True)
    assert house.off() == {house.tv}
    assert house.freezer not in house.manager.overrides
    assert house.manager.holiday_devices == [house.tv]


async def test_turning_it_on_again_keeps_the_holiday_that_runs(hass: HomeAssistant) -> None:
    house = await House(hass).build()
    await house.call("start_holiday", device_id=[house.tv, house.radio], until="2030-01-05")
    assert _switch(hass).attributes["until"] == "2030-01-05"
    await _turn(hass, True)
    assert house.off() == {house.tv, house.radio}
    assert _switch(hass).attributes["until"] == "2030-01-05"


async def test_a_holiday_from_the_switch_counts_as_started_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Holiday mode by itself does not end it when somebody comes home, and does not start another one."""
    house = await _away_house(hass, freezer)
    house.manager.remember_holiday_devices([house.tv])
    await _turn(hass, True)
    assert house.auto.by is None and house.auto.away_done
    _everybody(hass, "home")
    await house.look()
    assert house.off() == {house.tv}, "somebody at home does not end a holiday that was started by hand"
    await _turn(hass, False)
    assert house.off() == set()


async def test_the_switch_ends_a_holiday_that_started_by_itself_for_good(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=25))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    state = _switch(hass)
    assert (state.state, state.attributes["by"]) == ("on", "away")

    await _turn(hass, False)
    assert house.off() == set() and _switch(hass).state == "off"
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set(), "the same absence does not start it again"


async def test_the_switch_is_on_again_after_a_restart_and_there_is_one(hass: HomeAssistant) -> None:
    house = await House(hass).build(**AWAY)
    await house.call("start_holiday", device_id=[house.tv])
    registry = er.async_get(hass)
    unique_id = registry.async_get(HOLIDAY).unique_id
    assert unique_id == f"{house.od.entry_id}_holiday"

    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    await house.look()
    assert _switch(hass).state == "on"
    assert _switch(hass).attributes["devices"] == [house.tv]
    assert house.off() == {house.tv}
    mine = [e for e in er.async_entries_for_config_entry(registry, house.od.entry_id) if e.unique_id == unique_id]
    assert [e.entity_id for e in mine] == [HOLIDAY]
    assert registry.async_get(HOLIDAY).platform == DOMAIN
