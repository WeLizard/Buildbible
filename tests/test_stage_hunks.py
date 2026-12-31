"""tools/stage_hunks.py and tools/check_staged.py: a commit from a checkout where other agents are at work."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_staged  # noqa: E402
import stage_hunks  # noqa: E402

COMMITTED = "import a\r\n\r\ndef one():\r\n    return 1\r\n\r\ndef two():\r\n    return 2\r\n\r\nEND = 0\r\n"
WORKING = ("import a\nimport foreign\nimport mine\n\ndef one():\n    return 'mine'\n\ndef two():\n    return 'foreign'\n\nEND = 0\n\n"
           "def three():\n    return 'mine'\n")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True).stdout.decode("utf-8")
    git("init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("core.autocrlf", "false")):
        git("config", key, value)
    (tmp_path / "m.py").write_bytes(COMMITTED.encode())
    git("add", "."), git("commit", "-qm", "one")
    (tmp_path / "m.py").write_bytes(WORKING.replace("\n", "\r\n").encode())
    monkeypatch.chdir(tmp_path)
    return tmp_path, git


def test_only_my_hunks_go_to_the_index_and_the_rest_is_named(repo, capsys):
    folder, git = repo
    assert stage_hunks.main(["m.py", "--with", "mine", "--drop", "^import foreign"]) == 0
    staged = git("show", ":m.py")
    assert staged == ("import a\r\nimport mine\r\n\r\ndef one():\r\n    return 'mine'\r\n\r\ndef two():\r\n    return 2\r\n\r\nEND = 0\r\n\r\n"
                      "def three():\r\n    return 'mine'\r\n")
    said = capsys.readouterr().out
    assert "взято кусков 3, оставлено 1" in said and "return 2" in said.split("не моё")[1]
    assert (folder / "m.py").read_bytes() == WORKING.replace("\n", "\r\n").encode(), "the working copy is as it was"


def test_hunks_are_left_out_by_a_word_and_a_list_names_several_files(repo):
    folder, git = repo
    (folder / "new file.py").write_bytes(b"x = 1\n")
    (folder / "mine.txt").write_text('m.py --without foreign\n\n"new file.py"\n', encoding="utf-8")
    assert stage_hunks.main(["--list", "mine.txt"]) == 0
    assert "foreign" not in git("show", ":m.py") and "three" in git("show", ":m.py")
    assert git("show", ":new file.py") == "x = 1\n"


def test_nothing_that_fits_is_an_error_and_the_index_stays(repo):
    _, git = repo
    assert stage_hunks.main(["m.py", "--with", "no such word"]) == 2
    assert git("diff", "--cached", "--name-only") == ""


def test_the_staged_state_is_tested_and_not_the_working_copy(repo, capsys, monkeypatch):
    folder, git = repo
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    (folder / "tests").mkdir()
    for name in ("one", "two"):
        (folder / "tests" / f"test_{name}.py").write_text("def test_it():\n    assert True\n", encoding="utf-8")
    git("add", "tests")
    (folder / "tests" / "test_two.py").write_text("def test_it():\n    assert False, 'unfinished'\n", encoding="utf-8")
    assert check_staged.main(["--parts", "2"]) == 0
    assert capsys.readouterr().out.count("1 passed") == 2
    git("add", "tests")
    assert check_staged.main(["tests/test_two.py"]) != 0
    assert "unfinished" in capsys.readouterr().out
    assert check_staged.main(["tests/test_absent.py"]) == 2


def test_the_tests_do_not_write_into_an_index_of_the_callers_own(repo, monkeypatch):
    """Two agents in one folder: each commits through an index of his own, named by GIT_INDEX_FILE."""
    folder, git = repo
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setenv("GIT_INDEX_FILE", str(folder / "own-index"))
    git("read-tree", "HEAD")
    (folder / "tests").mkdir()
    (folder / "tests" / "test_git.py").write_text(
        "import subprocess\n\n\ndef test_it(tmp_path):\n    (tmp_path / 'other.txt').write_text('x')\n"
        "    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True)\n"
        "    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)\n", encoding="utf-8")
    git("add", "tests")
    assert check_staged.main(["--parts", "1"]) == 0
    assert git("ls-files").split() == ["m.py", "tests/test_git.py"]
