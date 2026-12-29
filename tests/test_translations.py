"""Every language has every text, with the same placeholders, and the panel knows every reason."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

from custom_components.off_duty.alerts import message_text

ROOT = Path(__file__).parent.parent / "custom_components/off_duty"
PANEL = (ROOT / "www/off-duty-panel.js").read_text(encoding="utf-8")
# The dashboard card has its texts in the same files.
CARD = (ROOT / "www/off-duty-card.js").read_text(encoding="utf-8")
# What both draw the timeline with.
BARS = (ROOT / "www/off-duty-bars.js").read_text(encoding="utf-8")
# What the labels to print are made with.
LABEL = (ROOT / "www/off-duty-label.js").read_text(encoding="utf-8")
# What somebody corrects a text with.
CORRECT = (ROOT / "www/off-duty-correct.js").read_text(encoding="utf-8")
# It says its texts with words of Home Assistant or of the card, and has none of its own.
WRAP_EDITOR = (ROOT / "www/off-duty-wrap-editor.js").read_text(encoding="utf-8")


def _list(script: str, name: str) -> list[str]:
    """A list of the script, which may run over several lines and end with a comma."""
    found = re.search(rf"const {name} = (\[.*?\]);", script, re.S)[1]
    return json.loads(re.sub(r",\s*\]", "]", found))


def _map(script: str, name: str) -> dict[str, str]:
    """A small object of the script, such as { nn: "nb" }."""
    return dict(re.findall(r'"?([\w-]+)"?: "([\w-]+)"', re.search(rf"const {name} = \{{(.*?)\}};", script)[1]))


LANGUAGES = _list(PANEL, "LANGUAGES")
STRING = r'("(?:[^"\\]|\\.)*")'
# The plural forms whose number is always written out: "one" is also used for 21 in Russian.
# Japanese and Korean have one form for every number.
FOUR = {"one", "few", "many", "other"}
FORMS = {"cs": FOUR, "pl": FOUR, "ru": FOUR, "uk": FOUR, "ja": {"other"}, "ko": {"other"}}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{\w+\}", text))


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    found = {}
    for key, value in data.items():
        found.update(_flat(value, f"{prefix}{key}.") if isinstance(value, dict) else {f"{prefix}{key}": value})
    return found


def _panel_texts() -> tuple[set[str], set[str]]:
    """The texts in the panel's script: plain ones, and those with plural forms."""
    return _texts(PANEL)


def _texts(script: str) -> tuple[set[str], set[str]]:
    plain = {json.loads(text) for text in re.findall(rf"\b[tN]\(\s*{STRING}", script)}
    counted = {json.loads(text) for text in re.findall(rf"\btn\([^,]+,\s*{STRING[1:-1]},\s*{STRING}", script)}
    return plain, counted


def test_the_card_has_the_languages_of_the_panel() -> None:
    assert _list(CARD, "LANGUAGES") == LANGUAGES
    for name in ("SAME_AS", "PLURALS"):
        assert _map(CARD, name) == _map(PANEL, name)


def test_a_language_without_its_own_file_gets_one_that_exists() -> None:
    """Nynorsk reads the Bokmål texts, and Portuguese counts as Portugal does."""
    assert _map(PANEL, "SAME_AS") == {"nn": "nb", "no": "nb"}
    assert set(_map(PANEL, "SAME_AS").values()) <= set(LANGUAGES)
    assert _map(PANEL, "PLURALS") == {"pt": "pt-PT"}
    assert set(_map(PANEL, "PLURALS")) <= set(LANGUAGES)


def test_every_language_is_in_both_folders() -> None:
    assert sorted(LANGUAGES) == sorted(p.stem for p in (ROOT / "www/i18n").glob("*.json"))
    assert sorted([*LANGUAGES, "en"]) == sorted(p.stem for p in (ROOT / "translations").glob("*.json"))
    assert _load(ROOT / "strings.json") == _load(ROOT / "translations/en.json")


@pytest.mark.parametrize("language", LANGUAGES)
def test_panel(language: str) -> None:
    plain, counted = _panel_texts()
    assert len(plain) > 200 and len(counted) > 10
    texts = _load(ROOT / f"www/i18n/{language}.json")
    card, card_counted = _texts(CARD)
    assert len(card) > 30 and len(card_counted) == 4
    bars, bars_counted = _texts(BARS)
    assert len(bars) > 20 and len(bars_counted) == 2
    assert _texts(WRAP_EDITOR) == (set(), set())
    label, label_counted = _texts(LABEL)
    assert len(label) > 10 and not label_counted
    correct, correct_counted = _texts(CORRECT)
    assert len(correct) > 10 and not correct_counted
    plain, counted = plain | card | bars | label | correct, counted | card_counted | bars_counted
    assert set(texts) == plain | counted
    for english, translated in texts.items():
        if english in counted:
            assert set(translated) in (FORMS.get(language, {"one", "other"}), {"other"}), english
            forms = translated
        else:
            forms = {"other": translated}
        for form, text in forms.items():
            missing = _placeholders(english) ^ _placeholders(text)
            assert not missing or (form == "one" and missing == {"{n}"}), text
            assert text.strip() and not re.search(r'["<>&]', text), text


@pytest.mark.parametrize("language", LANGUAGES)
def test_home_assistant_texts(language: str) -> None:
    english, texts = _flat(_load(ROOT / "strings.json")), _flat(_load(ROOT / f"translations/{language}.json"))
    assert set(texts) == set(english)
    for key, text in texts.items():
        assert _placeholders(text) == _placeholders(english[key]), key
        assert text == text.strip() != "", key


def _texts_in(node: ast.AST) -> list[str]:
    """The strings in an expression, with {} for what an f-string fills in."""
    if isinstance(node, ast.JoinedStr):
        return ["".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)]
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) and " " in node.value else []
    if isinstance(node, ast.IfExp):
        return _texts_in(node.body) + _texts_in(node.orelse)
    if isinstance(node, ast.Tuple | ast.BoolOp):
        return [text for value in getattr(node, "elts", getattr(node, "values", [])) for text in _texts_in(value)]
    return []


def test_the_panel_knows_every_reason() -> None:
    """Reasons and notes are written in English by the manager and the visits, and translated by the panel."""
    written: set[str] = set()
    for name in ("rules.py", "manager.py", "visits.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in (
                "log_action",
                "log_cause",
                "_reminder_over",
                "_log_raw",
                "_setup",
            ):
                written.update(text for arg in node.args for text in _texts_in(arg))
            elif isinstance(node, ast.Assign) and getattr(
                node.targets[0], "attr", getattr(node.targets[0], "id", "")
            ) in (
                "note",
                "reason",
                "ended",
                "why",
            ):
                written.update(_texts_in(node.value))
            elif isinstance(node, ast.FunctionDef) and node.name in ("rule_says_off", "_entry_for"):
                for found in ast.walk(node):
                    if isinstance(found, ast.Return) and found.value:
                        written.update(_texts_in(found.value))
    assert len(written) > 25
    known = {re.sub(r"\{\w+\}", "{}", text) for text in _panel_texts()[0]}
    assert written - known == set()


async def test_notifications_use_the_language_of_home_assistant(hass: HomeAssistant) -> None:
    from .conftest import add_off_duty

    await add_off_duty(hass, {})
    assert await message_text(hass, "missing_title", name="Freezer") == "Freezer is missing"
    await hass.config.async_update(language="de")
    await hass.async_block_till_done()
    assert await message_text(hass, "missing_title", name="Freezer") == "Freezer fehlt"
    await hass.config.async_update(language="ja")
    await hass.async_block_till_done()
    assert await message_text(hass, "missing_title", name="Freezer") == "Freezer が見つかりません"
    # A language Off Duty has no texts for stays English.
    await hass.config.async_update(language="el")
    await hass.async_block_till_done()
    assert await message_text(hass, "missing_title", name="Freezer") == "Freezer is missing"
