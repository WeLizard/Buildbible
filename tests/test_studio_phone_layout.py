"""The Studio on a phone (owner 19.12.2026: «BB на мобильных устройствах похоже на издевательство»).

The first screen of a page must be its content: the narrow rules of studio.css stay last in the file, shorten the
project's title block, the explanations and the rows of filter buttons, and a tap opens a shortened explanation.
A workshop picked in the phone menu closes the menu, so the opened screen is not hidden under it.
The legacy screens fit a phone too: «Документы» go into one column when the section itself is narrow, and a finger
moves the node canvases of the graph and the assembler."""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def _phone_block(css: str) -> str:
    """The phone rules at the end of the file: they override the earlier narrow rules of the same screens."""
    start = css.index("/* A phone (≤600 px;")
    return css[start:]


def test_phone_rules_come_last_and_cover_the_crowded_screens():
    css = (WEB / "studio.css").read_text(encoding="utf-8")
    block = _phone_block(css)
    for selector in (".pj-section-picker", ".pj-chips", ".mt-kinds .cat-facet-opts", ".push-line", ".at-decide", ".cx-depot-bar",
                     ".tl-web-app-field", ".wb-asset-name", ".is-unclamped[class]"):
        assert selector in block, selector
    # The end of a filter row must be visible without guessing that a hidden scrollbar exists.
    assert ".tb-facts" not in css
    for selector in (".pj-chips", ".mt-kinds .cat-facet-opts", ".filter-pills", ".tools-palette-bar"):
        rules = re.findall(re.escape(selector) + r"[^{}]*\{([^}]*)\}", block)
        assert any("flex-wrap: wrap" in rule for rule in rules)
        assert not any("flex-wrap: nowrap" in rule and "overflow-x: auto" in rule for rule in rules)


def test_narrow_toolbars_keep_steps_and_scene_controls_in_reach():
    extensions = WEB.parent / "extensions"
    layout = (WEB / "toolview-layout.css").read_text(encoding="utf-8")
    projection = (extensions / "editor_studio/ui/projection/bb.css").read_text(encoding="utf-8")
    bench = (extensions / "motion_studio/ui/bench/bench.css").read_text(encoding="utf-8")
    assert re.search(r"\.tv-modes\.is-steps\s*\{[^}]*grid-template-columns: repeat\(auto-fit", layout)
    assert re.search(r"#modes\s*\{[^}]*flex-wrap: wrap", projection)
    assert re.search(r"\.bn-set \.bn-field\s*\{[^}]*flex-direction: column", bench)


def test_a_tap_opens_a_shortened_explanation_and_a_workshop_closes_the_menu():
    js = (WEB / "studio.js").read_text(encoding="utf-8")
    assert "text.classList.toggle('is-unclamped')" in js
    assert "'.nav-project, .nav-item, .nav-tool'" in js


def test_legacy_screens_fit_a_phone():
    css = (WEB / "studio.css").read_text(encoding="utf-8")
    block = _phone_block(css)
    for selector in (".legacy-acts", ".ecc-cols", ".card-acts", ".tools-viewport-wrapper", ".inspector-viewport-wrapper",
                     ".motion-graph-panel"):
        assert selector in block, selector
    assert "minmax(min(100%, 320px), 1fr)" in css
    docs = css[css.index("@container docs (max-width: 640px)"):]
    assert "#view-docs { container: docs / inline-size; }" in css
    assert re.search(r"\.document-workspace \{[^}]*flex-direction: column", docs)
    assert re.search(r"\.file-nav \{[^}]*width: auto !important", docs)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.count('class="legacy-acts"') == 4 and 'class="ecc-cols"' in html


def test_a_finger_moves_the_node_canvases():
    js = (WEB / "nodegraph.js").read_text(encoding="utf-8")
    assert "'mousedown'" not in js and "'mousemove'" not in js and "'mouseup'" not in js
    assert "pinEl.releasePointerCapture(e.pointerId)" in js
    css = (WEB / "studio.css").read_text(encoding="utf-8")
    assert re.search(r"\.node-canvas-container \{[^}]*touch-action: none", css)
