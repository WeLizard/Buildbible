"""tools/stage_cards.py: only the named cards go to the index, with the committed line endings."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import stage_cards  # noqa: E402


COMMITTED = "# TASKS\r\n\r\n- [ ] **V-1 One.** a\r\n- [ ] **V-2 Two.** b\r\n- [ ] **V-5 Five.** e\r\n"
WORKING = ("# TASKS\n\n- [ ] **V-1 One.** a\n- [x] **V-2 Two.** done\n- [~] **V-3 Someone else.** wip\n"
           "- [ ] **V-5 Five.** e, edited by another agent\n- [x] **V-6 Six.** new\n")


def test_merge_takes_only_named_cards_and_keeps_line_endings():
    text = stage_cards.merge(COMMITTED, WORKING, ["V-2", "V-6"])
    assert text == ("# TASKS\r\n\r\n- [ ] **V-1 One.** a\r\n- [x] **V-2 Two.** done\r\n"
                    "- [ ] **V-5 Five.** e\r\n- [x] **V-6 Six.** new\r\n")


def test_new_card_goes_after_the_nearest_committed_card():
    # V-3 sits after V-2 in the working copy; V-2 is committed, so V-3 follows it.
    text = stage_cards.merge(COMMITTED, WORKING, ["V-3"])
    assert text.split("\r\n")[4] == "- [~] **V-3 Someone else.** wip"


def test_unknown_card_is_refused():
    with pytest.raises(ValueError):
        stage_cards.merge(COMMITTED, WORKING, ["V-9"])


def test_stages_the_index_and_leaves_the_working_copy(tmp_path, monkeypatch, capsys):
    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout
    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    git("config", "core.autocrlf", "false")
    (tmp_path / "TASKS.md").write_bytes(COMMITTED.encode())
    git("add", "TASKS.md")
    git("commit", "-qm", "init")
    (tmp_path / "TASKS.md").write_bytes(WORKING.encode())
    monkeypatch.chdir(tmp_path)
    assert stage_cards.main(["TASKS.md", "V-2"]) == 0
    staged = subprocess.run(["git", "show", ":TASKS.md"], cwd=tmp_path, check=True, capture_output=True).stdout
    assert staged == COMMITTED.replace("- [ ] **V-2 Two.** b", "- [x] **V-2 Two.** done").encode()
    assert (tmp_path / "TASKS.md").read_bytes() == WORKING.encode()

    # somebody's work in the shared index would leave with this commit: nothing is added to it without a word
    (tmp_path / "other.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "other.py")
    capsys.readouterr()
    assert stage_cards.main(["TASKS.md", "V-6"]) == 3
    assert "other.py" in capsys.readouterr().err
    assert "V-6" not in git("show", ":TASKS.md")
    assert stage_cards.main(["TASKS.md", "V-6", "--mine"]) == 0
    both = git("show", ":TASKS.md")
    assert "V-6" in both and "- [x] **V-2 Two.** done" in both
