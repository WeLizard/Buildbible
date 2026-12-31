"""tools/carry_main.py: a shared checkout goes forward, the unfinished edits of others in it stay."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import carry_main  # noqa: E402

TEN = "".join(f"line {n}\n" for n in range(1, 11))


def _git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args], cwd=repo, check=True,
                          capture_output=True).stdout.decode("utf-8").strip()


@pytest.fixture
def shared(tmp_path):
    """A checkout one commit behind: the new one changes the first line of a.txt, brings new.txt and a picture."""
    repo = tmp_path / "shared"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "core.autocrlf", "false")
    for name in ("a.txt", "b.txt"):
        (repo / name).write_bytes(TEN.encode())
    (repo / "p.webp").write_bytes(b"\0one")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "one")
    _git(repo, "checkout", "-q", "-b", "next")
    (repo / "a.txt").write_bytes(TEN.replace("line 1\n", "first\n").encode())
    (repo / "new.txt").write_bytes(b"new\n")
    (repo / "p.webp").write_bytes(b"\0two")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "two")
    _git(repo, "checkout", "-q", "main")
    return repo


def _state(repo):
    return {p.name: p.read_bytes() for p in repo.iterdir() if p.is_file()}, _git(repo, "rev-parse", "HEAD")


def test_edits_of_others_stay_in_a_file_that_came_in(shared):
    (shared / "a.txt").write_bytes(TEN.replace("line 9\n", "ninth, not finished\n").encode())
    (shared / "b.txt").write_bytes((TEN + "more\n").encode())
    (shared / "mine.txt").write_bytes(b"not in git\n")
    told = carry_main.carry(shared, "next")
    assert _git(shared, "rev-parse", "HEAD") == _git(shared, "rev-parse", "next")
    assert _git(shared, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert (shared / "a.txt").read_text() == TEN.replace("line 1\n", "first\n").replace("line 9\n", "ninth, not finished\n")
    assert (shared / "b.txt").read_text() == TEN + "more\n" and (shared / "mine.txt").exists() and (shared / "new.txt").exists()
    assert told["both"] == ["a.txt"] and told["gone"] == told["new"] == []
    assert _git(shared, "diff", "--cached", "--name-only") == ""


def test_the_ends_of_lines_of_the_copy_are_kept(shared):
    (shared / "a.txt").write_bytes(TEN.replace("line 9\n", "ninth\n").replace("\n", "\r\n").encode())
    carry_main.carry(shared, "next")
    data = (shared / "a.txt").read_bytes()
    assert data.startswith(b"first\r\n") and b"ninth\r\n" in data and data.count(b"\n") == data.count(b"\r\n")


@pytest.mark.parametrize("name,data", [("a.txt", TEN.replace("line 1\n", "mine\n").encode()), ("p.webp", b"\0mine"), ("new.txt", b"mine\n")],
                         ids=["the same line", "a picture", "a file not in git yet"])
def test_what_does_not_fit_is_refused_and_nothing_is_touched(shared, capsys, name, data):
    (shared / name).write_bytes(data)
    (shared / "b.txt").write_bytes((TEN + "more\n").encode())
    before = _state(shared)
    assert carry_main.main(["next", "--repo", str(shared)]) == 1
    assert name in capsys.readouterr().err
    assert _state(shared) == before


def test_a_commit_in_the_making_and_a_commit_of_its_own_are_refused(shared):
    (shared / "b.txt").write_bytes(b"x\n")
    _git(shared, "add", "b.txt")
    with pytest.raises(carry_main.Refused, match="индексе"):
        carry_main.carry(shared, "next")
    _git(shared, "commit", "-q", "-m", "own")
    with pytest.raises(carry_main.Refused, match="слейте"):
        carry_main.carry(shared, "next")


def test_an_edit_that_has_come_in_with_the_commit_is_told(shared, capsys):
    (shared / "a.txt").write_bytes(TEN.replace("line 1\n", "first\n").encode())
    assert carry_main.main(["next", "--repo", str(shared)]) == 2
    assert "было +first" in capsys.readouterr().out
    assert _git(shared, "status", "--porcelain") == ""


def test_a_dry_run_only_tells(shared):
    (shared / "a.txt").write_bytes((TEN + "more\n").encode())
    before = _state(shared)
    assert carry_main.carry(shared, "next", dry=True)["both"] == ["a.txt"]
    assert _state(shared) == before
