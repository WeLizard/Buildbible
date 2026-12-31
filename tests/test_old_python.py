"""The program promises Python 3.10 (pyproject.toml), while the people who write it sit on a newer one. A string with a substitution is where
the two differ in silence: since 3.12 it may hold its own quotes, a line break or a backslash, and an older Python cannot read such a file at all."""
from __future__ import annotations

import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def newer_only(path):
    """(line, what is wrong) for every string an older Python would stumble on."""
    if sys.version_info < (3, 12):              # this Python stumbles itself
        try:
            compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
        except SyntaxError as error:
            return [(error.lineno, error.msg)]
        return []
    found, open_strings = [], []
    with tokenize.open(path) as source:
        for token in tokenize.generate_tokens(source.readline):
            text = token.string.lstrip("rRfFbBuU")
            if open_strings and token.type in (tokenize.FSTRING_START, tokenize.STRING) and text[0] == open_strings[-1][0][0]:
                found.append((token.start[0], "the same quotes inside"))
            if open_strings and token.type == tokenize.STRING and "\\" in text:
                found.append((token.start[0], "a backslash inside"))
            if open_strings and token.type == tokenize.COMMENT:
                found.append((token.start[0], "a comment inside"))
            if token.type == tokenize.FSTRING_START:
                open_strings.append((text, token.start[0]))
            elif token.type == tokenize.FSTRING_END:
                quotes, line = open_strings.pop()
                if len(quotes) == 1 and token.end[0] != line:
                    found.append((line, "it goes over two lines"))
    return found


@pytest.mark.parametrize("line", [
    "x = f\"{', '.join(a for a in (1,\n    2))}\"\n",
    "x = f\"{a[\"b\"]}\"\n",
    "x = f\"{'\\n'.join(a)}\"\n",
])
def test_a_string_only_a_newer_python_reads_is_seen(tmp_path, line):
    page = tmp_path / "page.py"
    page.write_text(line, encoding="utf-8")
    assert newer_only(page)


def test_an_ordinary_string_is_left_alone(tmp_path):
    page = tmp_path / "page.py"
    page.write_text("x = f\"{a['b']}\\n\" f'{c}'\ny = f'''{a[\"b\"]}\n{c}'''\n", encoding="utf-8")
    assert newer_only(page) == []


@pytest.mark.parametrize("folder", ["src", "tools", "tests"])
def test_every_file_can_be_read_by_the_oldest_python_we_promise(folder):
    broken = [f"{path.relative_to(ROOT).as_posix()}:{line}: {why}"
              for path in sorted((ROOT / folder).rglob("*.py")) for line, why in newer_only(path)]
    assert broken == []
