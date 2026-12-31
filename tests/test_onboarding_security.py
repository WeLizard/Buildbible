"""Security regression tests for read-only onboarding of third-party checkouts.

The observer must never dereference linked paths outside the scanned root or
serialize Git authentication material in reports sent to agents.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from buildbible.onboarding.observe import _safe_git_remote, observe_project
from buildbible.onboarding import render_markdown


def _write(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


if os.name != "nt":
    def test_work_register_skips_external_markdown_and_index_symlinks(tmp_path):
        """A task-directory's glob and README lookup may not bypass the walk filter."""
        project = tmp_path / "product"
        cards = project / "docs" / "tasks"
        _write(project, "docs/tasks/A-1.md", "# First legit task\nStatus: open\n")
        _write(project, "docs/tasks/B-2.md", "# Second legit task\nStatus: blocked\n")

        other = tmp_path / "other-private-repo"
        external = _write(other, "PRIVATE.md", "# FAKE_SECRET_EXTERNAL_REFERENCE\nStatus: done\n")
        index = _write(
            other,
            "INDEX.md",
            "| ID | Status |\n|---|---|\n| 1 | FAKE_SECRET_INDEX |\n| 2 | FAKE_SECRET_INDEX |\n",
        )
        try:
            (cards / "C-3.md").symlink_to(external)
            (cards / "README.md").symlink_to(index)
        except (NotImplementedError, OSError) as exc:
            raise AssertionError(f"POSIX symlink creation failed: {exc}") from exc

        result = observe_project(project)
        serialized = json.dumps(result, ensure_ascii=False)
        markdown = render_markdown(result)
        assert "FAKE_SECRET_EXTERNAL_REFERENCE" not in serialized + markdown
        assert "FAKE_SECRET_INDEX" not in serialized + markdown
        assert "other-private-repo" not in serialized + markdown
        queues = {q["path"]: q for q in result["registers"]["queue"]}
        assert queues["docs/tasks"]["items"] == 2
        assert queues["docs/tasks"]["by_status"] == {"open": 1, "blocked": 1}
        assert {s["path"] for s in queues["docs/tasks"]["sample"]} == {
            "docs/tasks/A-1.md", "docs/tasks/B-2.md"
        }
        assert result["read_only"]["unchanged"] is True


    def test_external_directory_symlink_does_not_add_shadow_queue(tmp_path):
        project = tmp_path / "product"
        _write(project, "README.md", "# Product\n")
        external = tmp_path / "outside"
        _write(external, "TASKS.md", "# FAKE_SECRET_OUTSIDE_QUEUE\n- [ ] private\n")
        try:
            (project / "tasks").symlink_to(external, target_is_directory=True)
        except (NotImplementedError, OSError) as exc:
            raise AssertionError(f"POSIX directory symlink creation failed: {exc}") from exc
        report = observe_project(project)
        assert "FAKE_SECRET_OUTSIDE_QUEUE" not in json.dumps(report, ensure_ascii=False)
        assert not any(q["path"].startswith("tasks") for q in report["registers"]["queue"])



if os.name == "nt":
    def test_external_windows_junction_is_excluded(tmp_path):
        """Junctions can exist without symlink privileges on Windows."""
        project = tmp_path / "product"
        project.mkdir()
        external = tmp_path / "outside"
        _write(external, "TASKS.md", "# FAKE_SECRET_JUNCTION_QUEUE\n- [ ] private\n")
        junction = project / "tasks"
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(external)],
            capture_output=True, text=True,
        )
        if created.returncode != 0:
            raise AssertionError(f"Cannot create test junction: {created.stderr}")
        report = observe_project(project)
        assert "FAKE_SECRET_JUNCTION_QUEUE" not in json.dumps(report, ensure_ascii=False)
        assert not any(q["path"].startswith("tasks") for q in report["registers"]["queue"])



@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://user:FAKE_PASSWORD_123@example.com/org/repo.git?token=FAKE_QUERY_456#f",
            "https://example.com/org/repo.git",
        ),
        (
            "ssh://git:FAKE_SSH_PASSWORD@git.example.org:2222/team/project.git?key=NOPE",
            "ssh://git.example.org:2222/team/project.git",
        ),
        ("git@github.com:org/public-repo.git", "github.com:org/public-repo.git"),
        ("/home/owner/private/checkout", "[local or unsupported remote]"),
        ("file:///home/owner/private/checkout", "[local or unsupported remote]"),
        ("https://user:pw@[not-a-valid-ipv6/repo", "[invalid remote]"),
    ],
)
def test_git_remote_redaction_preserves_origin_without_credentials(raw, expected):
    assert _safe_git_remote(raw) == expected


def test_real_git_remote_credentials_do_not_escape_into_report_or_cli(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _write(project, "README.md", "# Пример приватного проекта\n")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    subprocess.run(
        ["git", "-C", str(project), "remote", "add", "origin",
         "https://user:FAKE_PASSWORD_123@example.com/owner/repo.git?token=FAKE_QUERY_456"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(project), "remote", "add", "mirror",
         "git@github.com:example/mirror.git"], check=True,
    )

    report = observe_project(project)
    remotes = report["project"]["git"]["remotes"]
    assert "https://example.com/owner/repo.git" in remotes
    assert "github.com:example/mirror.git" in remotes
    assert report["read_only"]["unchanged"] is True
    payload = json.dumps(report, ensure_ascii=False) + render_markdown(report)
    assert "FAKE_PASSWORD_123" not in payload
    assert "FAKE_QUERY_456" not in payload
    assert "user@" not in payload

    source = Path(__file__).resolve().parents[1] / "src"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        entry for entry in (str(source), env.get("PYTHONPATH", "")) if entry
    )
    child = subprocess.run(
        [sys.executable, "-m", "buildbible.cli", "observe", str(project), "--stdout", "json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=35, encoding="utf-8",
    )
    assert child.returncode == 0, child.stderr
    assert "FAKE_PASSWORD_123" not in child.stdout
    assert "FAKE_QUERY_456" not in child.stdout
    assert json.loads(child.stdout)["project"]["git"]["remotes"] == remotes
