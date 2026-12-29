"""The label to print: what is on it, who gets it, and that its QR code is still the one that was checked."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WWW = Path(__file__).parent.parent / "custom_components/off_duty/www"
LABEL = (WWW / "off-duty-label.js").read_text(encoding="utf-8")
PANEL = (WWW / "off-duty-panel.js").read_text(encoding="utf-8")
PAGE = "/off-duty?device=0123456789abcdef0123456789abcdef"

# A digest of each code, as three others make it and read it: qrcodegen and python-qrcode gave the same modules,
# and zxing-cpp read the text. From an address at home to the longest one there can be.
CODES = {
    "a": "e8ab680854e4019c",
    f"http://192.168.1.40:8123{PAGE}": "d4d9fbd6d87f7c74",
    f"https://{'a' * 63}.ui.example.org{PAGE}": "7cd02142cc0a0078",
    f"https://{'.'.join(letter * 63 for letter in 'abc')}.{'d' * 61}:65535{PAGE}": "af87353804fedaf9",
}


def test_the_codes_are_the_ones_that_were_read(tmp_path: Path) -> None:
    if (node := shutil.which("node")) is None:
        pytest.skip("needs Node.js")
    (tmp_path / "label.mjs").write_text(LABEL, encoding="utf-8")
    (tmp_path / "run.mjs").write_text(
        'import { encode } from "./label.mjs";\n'
        "const texts = JSON.parse(process.argv[2]);\n"
        'console.log(JSON.stringify(texts.map((text) => encode(text).map((row) => row.join("")).join("\\n"))));\n'
    )
    asked = [node, str(tmp_path / "run.mjs"), json.dumps(list(CODES))]
    found = json.loads(subprocess.run(asked, capture_output=True, check=True, text=True).stdout)
    assert {
        text: hashlib.sha256(code.encode()).hexdigest()[:16] for text, code in zip(CODES, found, strict=True)
    } == CODES
    # The longest address is a code of version 13: 69 modules on a side.
    assert [code.count("\n") + 1 for code in found] == [21, 37, 49, 69]


def test_a_label_is_made_in_the_browser() -> None:
    """Nothing is loaded and nothing is sent. The panel asks Home Assistant for its addresses, and that is all."""
    assert not re.search(
        r"fetch\(|XMLHttpRequest|sendBeacon|callWS|callService|WebSocket|^import |import\(", LABEL, re.M
    )
    assert not re.search(r"https?://", LABEL)
    asks = PANEL[PANEL.index("  async _askLabels(") : PANEL.index("  /** How the panel says what is with the bars. */")]
    assert re.findall(r'type: "([^"]+)"', asks) == ["network/url"]


def test_what_is_private_is_not_on_a_label() -> None:
    asks = PANEL[PANEL.index("  async _askLabels(") : PANEL.index("  /** How the panel says what is with the bars. */")]
    # The place goes to the dialog, which leaves it out until it is ticked. The note does not get that far.
    assert "place: d.rule.stored_at" in asks
    assert ".note" not in asks
    assert 'tick("label_place", t("Where it is kept"), false)' in LABEL
    # Somebody who may only look has no button for it.
    looks = re.search(r"const LOOKS = new Set\((\[.*?\])\);", PANEL)[1]
    assert not {"label", "several-label"} & set(json.loads(looks))
