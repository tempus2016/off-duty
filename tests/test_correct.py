"""Correcting a text: which text it is, and that nothing of the house can get into the issue. www/off-duty-correct.js."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import pytest

WWW = Path(__file__).parent.parent / "custom_components/off_duty/www"
CORRECT = (WWW / "off-duty-correct.js").read_text(encoding="utf-8")
PANEL = (WWW / "off-duty-panel.js").read_text(encoding="utf-8")
LANGUAGES = sorted(file.stem for file in (WWW / "i18n").glob("*.json"))
FORM = (Path(__file__).parent.parent / ".github/ISSUE_TEMPLATE/feature_request.yml").read_text(encoding="utf-8")

TEXTS = {
    "Off duty": "Außer Dienst",
    "Off": "Aus",
    "{name} is away": "{name} ist weg",
    "{first} and {second}": "{first} und {second}",
    "{n} devices": {"one": "Ein Gerät", "other": "{n} Geräte"},
    "Its plug is off": "Seine Steckdose ist aus",
}


def _run(tmp_path: Path, script: str, *given: Any) -> Any:
    if (node := shutil.which("node")) is None:
        pytest.skip("needs Node.js")
    (tmp_path / "correct.mjs").write_text(CORRECT, encoding="utf-8")
    (tmp_path / "given.json").write_text(json.dumps(given), encoding="utf-8")
    (tmp_path / "run.mjs").write_text(
        'import { readFileSync } from "node:fs";\n'
        'import { address, find, notes, same, written, wrong } from "./correct.mjs";\n'
        f'const given = JSON.parse(readFileSync("{tmp_path}/given.json", "utf8"));\n'
        f"console.log(JSON.stringify((() => {{ {script} }})()));\n",
        encoding="utf-8",
    )
    done = subprocess.run([node, str(tmp_path / "run.mjs")], capture_output=True, text=True, check=False)
    assert not done.returncode, done.stderr
    return json.loads(done.stdout)


def _find(tmp_path: Path, wrote: list[Any], pieces: list[str], names: list[str] | None = None) -> list[str]:
    """The texts found in what is on the page. `wrote`: what t() gave out, as [said, key, form, values]."""
    script = """
      const [texts, wrote, pieces, names] = given;
      const book = notes(texts);
      for (const one of wrote) book.note(...one);
      return find(pieces, written(book.all, (html) => html), names).map((one) => one.text);
    """
    return _run(tmp_path, script, TEXTS, wrote, pieces, names or [])


OFF = ["Außer Dienst", "Off duty", "", {}]
SWITCHED_OFF = ["Aus", "Off", "", {}]
AWAY = ["Zebrafink ist weg", "{name} is away", "", {"name": "Zebrafink"}]
PLUG = ["Seine Steckdose ist aus", "Its plug is off", "", {}]


def test_a_text_is_found_by_how_it_reads(tmp_path: Path) -> None:
    assert _find(tmp_path, [OFF, AWAY], ["Außer Dienst · Zebrafink ist weg"]) == ["{name} is away", "Off duty"]
    # Small in the middle of a sentence, and in pieces when the name has a mark of its own.
    assert _find(tmp_path, [OFF], ["TV: außer Dienst"]) == ["Off duty"]
    assert _find(tmp_path, [AWAY], ["Zebrafink", " ist weg"]) == ["{name} is away"]


def test_a_sentence_right_behind_another_one(tmp_path: Path) -> None:
    glued = [["Es ist aus. ", "Off", "", {}], ["Alles gut.", "Off duty", "", {}]]
    assert _find(tmp_path, glued, ["Es ist aus. Alles gut. Zebrafink"]) == ["Off", "Off duty"]


def test_a_text_in_another_one_counts_when_it_was_filled_in_there(tmp_path: Path) -> None:
    both = [
        "Seine Steckdose ist aus und Zebrafink ist weg",
        "{first} and {second}",
        "",
        {"first": PLUG[0], "second": AWAY[0]},
    ]
    found = _find(tmp_path, [both, PLUG, AWAY, SWITCHED_OFF], [both[0]])
    assert found == ["{first} and {second}", "Its plug is off", "{name} is away"]


def test_a_word_that_only_looks_like_a_text_is_none(tmp_path: Path) -> None:
    assert _find(tmp_path, [SWITCHED_OFF], ["Ausgang"]) == []
    assert _find(tmp_path, [SWITCHED_OFF], ["Licht Aus Flur"]) == []
    # In the name of a device, also when it stands alone there.
    assert _find(tmp_path, [SWITCHED_OFF], ["Licht (Aus)"], ["Licht (Aus)"]) == []
    assert _find(tmp_path, [SWITCHED_OFF], ["Licht (Aus)"]) == ["Off"]


def test_what_is_no_text_of_ours_is_not_noted(tmp_path: Path) -> None:
    """An error of an integration goes through t() too, and would end up as a text to correct."""
    assert _find(tmp_path, [["zebrafish failed", "zebrafish failed", "", {}]], ["zebrafish failed"]) == []
    assert _find(tmp_path, [["constructor", "constructor", "", {}]], ["constructor"]) == []


def test_a_text_from_before_it_began(tmp_path: Path) -> None:
    script = "return given[1].map((piece) => same(given[0], [piece]).map((one) => one.text));"
    assert _run(tmp_path, script, TEXTS, [" Außer Dienst ", "Zebrafink ist weg", "Ausgang"]) == [["Off duty"], [], []]


def test_it_keeps_no_more_than_the_last_texts(tmp_path: Path) -> None:
    script = """
      const book = notes(given[0]);
      for (let at = 0; at < 30000; at++) book.note(`${at} ist weg`, "{name} is away", "", { name: at });
      return [book.all.size, book.all.has("29999 ist weg"), book.all.has("1 ist weg")];
    """
    assert _run(tmp_path, script, TEXTS) == [20000, True, False]


def test_what_is_filled_in_has_to_stay(tmp_path: Path) -> None:
    script = "return given[0].map((one) => wrong(...one));"
    asked = [
        ["{name} ist weg", "{name} ist fort"],
        ["{name} ist weg", "Es ist fort"],
        ["Aus", "Aus {name}"],
        ["Aus", " Aus "],
        ["Aus", "  "],
        ["Ein Gerät", "{n} Gerät", "one"],
        ["{n} Gerät", "Ein Gerät", "one"],
        ["{n} Geräte", "Geräte", "other"],
    ]
    assert _run(tmp_path, script, asked) == ["", "holders", "holders", "none", "none", "", "", "holders"]


def _query(url: str) -> dict[str, str]:
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "github.com", "/tempus2016/off-duty/issues/new")
    return {key: value for key, (value,) in parse_qs(parts.query, strict_parsing=True).items()}


def test_the_issue(tmp_path: Path) -> None:
    one = {
        "code": "de",
        "text": "Off & on #1 + {name}",
        "form": "",
        "now": "Aus & an",
        "better": " a=b&title=x\n```@you ",
    }
    asked = _query(_run(tmp_path, "return address(given[0]);", one))
    assert set(asked) == {"template", "title", "problem", "solution"}
    assert asked["title"] == "Translation (de): Off & on #1 + {name}"
    assert "reads wrong in German (de)" in asked["problem"]
    assert "```text\nOff & on #1 + {name}\n```" in asked["problem"] and "```text\nAus & an\n```" in asked["problem"]
    # What somebody writes cannot end the block it is in, or it would tell @you.
    assert asked["solution"] == "A better translation:\n````text\na=b&title=x ```@you\n````"
    # The fields the form on GitHub has, and all it insists on. Read here, so that a change there is noticed.
    assert asked["template"] == "feature_request.yml"
    assert re.findall(r"^    id: (\w+)", FORM, re.M)[:2] == ["problem", "solution"]
    needed = re.findall(r"id: (\w+)(?:(?!id: ).)*?required: true", FORM, re.S)
    assert needed == ["problem"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_text_fits_in_the_address(tmp_path: Path, language: str) -> None:
    """Somebody who is not logged in gets the address inside another one, where each % is three signs."""
    texts = json.loads((WWW / f"i18n/{language}.json").read_text(encoding="utf-8"))
    script = """
      return Object.entries(given[1]).flatMap(([text, said]) =>
        Object.entries(typeof said === "string" ? { "": said } : said).map(([form, now]) => [text, now, address({ code: given[0], text, form, now, better: `${now}.` })]));
    """
    found = _run(tmp_path, script, language, texts)
    assert len(found) >= len(texts)
    for text, now, url in found:
        assert url and len(quote(url, safe="!'()*-._~")) <= 6000, text
        asked = _query(url)
        assert text in asked["problem"] and f"{now}." in asked["solution"]


def test_too_long_is_said_and_not_sent(tmp_path: Path) -> None:
    one = {"code": "ru", "text": "Off", "form": "", "now": "Выкл", "better": "ж" * 1000}
    assert _run(tmp_path, "return address(given[0]);", one) == ""


def test_nothing_is_sent_from_the_panel() -> None:
    assert not re.search(
        r"fetch\(|XMLHttpRequest|sendBeacon|callWS|callService|WebSocket|^import |import\(|window\.open|location",
        CORRECT,
        re.M,
    )
    assert re.findall(r"https?://[^\"`]+", CORRECT) == ["https://github.com/tempus2016/off-duty/issues/new"]
    assert 'target="_blank" rel="noopener noreferrer"' in CORRECT
    # The address is made of the file of the language and of what somebody writes, and of nothing on the page.
    assert re.findall(r"= bad \? \"\" : address\((.*?)\);", CORRECT) == [
        "{ code, text: one.text, form: one.form, now: now(one), better: better.value }"
    ]


def test_it_is_only_there_while_it_is_used() -> None:
    assert PANEL.count("import(new URL(`off-duty-correct.js${from.search}${again}`, from))") == 1
    assert PANEL.count("let given = null;") == 1
    assert PANEL.count("if (given") == 2
    start = PANEL.index("  async _correct(")
    assert not re.search(
        r"localStorage|sessionStorage|callWS", PANEL[start : PANEL.index("  /** What makes labels", start)]
    )
