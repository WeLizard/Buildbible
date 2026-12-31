"""The observe walk reads git's file list when available and skips generated folders otherwise."""
import subprocess
from pathlib import Path

import pytest

from buildbible.onboarding import observe_project
from buildbible.onboarding import observe as ob


def _write(root: Path, rel: str, text: str = "x\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _vcs(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
                   check=True, capture_output=True)


def _rels(walk):
    return {p.relative_to(walk.root).as_posix() for p in walk.files}


@pytest.fixture
def git_repo(tmp_path):
    root = tmp_path / "repo"
    _write(root, ".gitignore", "bin/\nobj/\n*.log\n")
    _write(root, "src/app.cs")
    _write(root, "docs/TASKS.md", "- [ ] one\n")
    for i in range(300):
        _write(root, f"bin/Debug/lib{i}.dll")
    _write(root, "bin/ignored.log")
    _vcs(root, "init", "-q")
    _vcs(root, "add", ".gitignore", "src", "docs")
    _vcs(root, "commit", "-q", "-m", "init")
    _write(root, "notes/new.md")  # untracked, not ignored
    return root


def test_git_walk_lists_tracked_and_untracked_not_ignored(git_repo):
    walk = ob._walk(git_repo.resolve())
    rels = _rels(walk)
    assert {"src/app.cs", "docs/TASKS.md", "notes/new.md", ".gitignore"} <= rels
    assert not any(r.startswith("bin/") for r in rels)
    assert {d.relative_to(walk.root).as_posix() for d in walk.dirs} == {"src", "docs", "notes"}


def test_git_walk_falls_back_when_git_fails(git_repo, monkeypatch):
    monkeypatch.setattr(ob, "_git_listed_files", lambda root: None)
    rels = _rels(ob._walk(git_repo.resolve()))
    assert "src/app.cs" in rels  # plain filesystem walk still works


def test_unchanged_proof_still_detects_real_change(git_repo, monkeypatch):
    real = ob._snapshot
    calls = []

    def snap(walk):
        data = real(walk)
        calls.append(1)
        if len(calls) == 1:
            _write(git_repo, "src/app.cs", "changed by someone\n")
        return data

    monkeypatch.setattr(ob, "_snapshot", snap)
    report = observe_project(git_repo)
    assert report["read_only"]["unchanged"] is False
    assert "src/app.cs" in report["read_only"]["changed_paths"]


def test_unchanged_proof_clean_on_quiet_repo(git_repo):
    assert observe_project(git_repo)["read_only"]["unchanged"] is True


def test_git_walk_does_not_touch_index(git_repo):
    index = git_repo / ".git" / "index"
    before = (index.stat().st_size, index.stat().st_mtime_ns)
    observe_project(git_repo)
    assert (index.stat().st_size, index.stat().st_mtime_ns) == before


def test_git_walk_rejects_symlinked_directory(git_repo, tmp_path):
    outside = tmp_path / "outside"
    _write(outside, "secret.md")
    link = git_repo / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:  # Windows without symlink rights: use a junction
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    rels = _rels(ob._walk(git_repo.resolve()))
    assert not any(r.startswith("linked/") for r in rels)


def test_filesystem_walk_skips_generated_dirs_by_context(tmp_path):
    root = tmp_path / "plain"
    _write(root, "App.sln")
    _write(root, "src/a.cs")
    _write(root, "bin/Debug/a.dll")
    _write(root, "packages/Foo/foo.dll")
    _write(root, "TestResults/r.trx")
    _write(root, ".nuget/x.nupkg")
    _write(root, "DerivedData/x")
    assert _rels(ob._walk(root.resolve())) == {"App.sln", "src/a.cs"}


def test_filesystem_walk_keeps_build_and_packages_without_marker(tmp_path):
    root = tmp_path / "mono"
    _write(root, "README.md")
    _write(root, "build/make.sh")
    _write(root, "packages/core/index.js")
    _write(root, "bin/tool.sh")
    rels = _rels(ob._walk(root.resolve()))
    assert {"build/make.sh", "packages/core/index.js", "bin/tool.sh"} <= rels


def test_filesystem_walk_skips_build_next_to_manifest(tmp_path):
    root = tmp_path / "web"
    _write(root, "package.json", "{}")
    _write(root, "dist/bundle.js")
    _write(root, "src/index.js")
    assert _rels(ob._walk(root.resolve())) == {"package.json", "src/index.js"}


def test_nested_checkouts_are_not_part_of_the_project_in_both_walks(git_repo, monkeypatch):
    _write(git_repo, "wt/copy/TASKS.md", "- [ ] copy\n")
    _write(git_repo, "wt/copy/.git", "gitdir: elsewhere\n")  # worktree/submodule: .git is a file
    _write(git_repo, "ext/clone/plugin.txt")
    _write(git_repo, "ext/clone/.git/HEAD", "ref: refs/heads/main\n")  # foreign clone: .git is a folder
    _write(git_repo, "ext/own.txt")  # same parent, not inside the clone
    for listed in (True, False):
        if not listed:
            monkeypatch.setattr(ob, "_git_listed_files", lambda root: None)
        rels = _rels(ob._walk(git_repo.resolve()))
        assert "notes/new.md" in rels and "ext/own.txt" in rels, listed
        assert not any(r.startswith(("wt/copy/", "ext/clone/")) for r in rels), listed
