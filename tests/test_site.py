"""The page of future tools for everybody is put together of what the Studio has, and says nothing that is only for us."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from buildbible.onboarding import in_work

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_site", ROOT / "tools" / "build_site.py")
site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(site)


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    return site.build(tmp_path_factory.mktemp("site") / "out")


def test_every_card_is_there_with_its_pictures(page):
    data, stubs = json.loads((page / "stubs.json").read_text(encoding="utf-8")), json.loads((ROOT / "catalog" / "stubs.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in data["stubs"]] == [s["id"] for s in stubs["stubs"]] and data["groups"] == stubs["groups"]
    for stub in data["stubs"]:
        for picture in stub.get("pictures", []):
            assert (page / "pictures" / picture["file"]).is_file() and (page / "pictures" / "small" / picture["file"]).is_file(), picture["file"]


def test_who_asked_for_a_tool_and_our_own_numbers_stay_at_home(page):
    data = json.loads((page / "stubs.json").read_text(encoding="utf-8"))
    assert not [s["id"] for s in data["stubs"] if {"source", "cards", "places"} & set(s)]


def test_the_page_is_whole_and_asks_github_alone(page):
    text = (page / "index.html").read_text(encoding="utf-8")
    assert "{{" not in text
    loaded = re.findall(r'(?:src|<link rel="(?:icon|stylesheet|apple-touch-icon)"[^>]*href)="([^"]+)"', text)
    assert len(loaded) >= 7 and not [name for name in loaded if not (page / name.split("?")[0]).is_file()]
    code = "".join((page / name).read_text(encoding="utf-8") for name in ("site.js", "stubs.js", "in-work.js", "controls.js", "words.js"))
    assert not re.search(r"https?://(?!www\.w3\.org)", code), "addresses come from the data: a copy of the project leads to its own place"
    assert code.count("fetch(") == 2, "the list of tools and, in the Studio, who makes what"
    asked = re.findall(r"<script>(.*?)</script>", text, re.S)[0]
    assert set(re.findall(r"https?://[\w.]+", asked)) == {"https://github.com", "https://api.github.com"} and asked.count("fetch(") == 1
    rules = json.loads((page / "stubs.json").read_text(encoding="utf-8"))["in_work"]
    assert rules["future"] in text and rules["repository"] in text and (ROOT / ".github" / "ISSUE_TEMPLATE" / rules["template"]).is_file()
    assert rules == in_work.rules(), "the page and the Studio ask the same and lead to the same places"


def test_the_rules_of_the_studio_are_taken_whole():
    css = site.taken(""":root { --a: 1; } nav.x { color: red; } .sb-pic, .other { color: blue; } /* { */
      button:not(.a, .b):hover, .c { top: 0; } @media (max-width: 9px) { .sb { top: 1px; } .z { top: 2px; } } @media print { .z { top: 3px; } } select:not([size], [multiple]) { top: 4px; }""")
    assert css.splitlines() == [":root {--a: 1;}", ".sb-pic {color: blue;}", "@media (max-width: 9px) {", ".sb {top: 1px;}", "}", "select:not([size], [multiple]) {top: 4px;}"]


def test_a_folder_with_other_things_is_left_alone(tmp_path):
    (tmp_path / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        site.build(tmp_path)
    assert (tmp_path / "mine.txt").is_file()


@pytest.mark.parametrize("n, words", [(1, "1 карточка"), (3, "3 карточки"), (12, "12 карточек"), (101, "101 карточка"), (126, "126 карточек")])
def test_the_number_agrees_with_its_word(n, words):
    assert site.counted(n) == words
