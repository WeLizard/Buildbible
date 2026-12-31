"""A relocation keeps identity and history, including competing writes and failed events.

Only temporary, made-up projects are used. Git identity checks never need a network.
"""
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from buildbible.core.exceptions import OptimisticLockError, ProjectNotFoundError
from buildbible.core.models import Source
from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import AdoptError, adopt_project
from buildbible.onboarding.brief import build_brief
from buildbible.onboarding.relink import relink
from buildbible.services.project_service import ProjectService
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore

ORIGIN = "https://example.invalid/team/project.git"


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def git(root, *args):
    # Pass a fresh environment for fixture repositories after tests of inherited Git routing.
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_COUNT"}
           and not k.upper().startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    return subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], env=env,
                          check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def product(root, *, origin=None, text="- [ ] **T1 Current work.**\n"):
    write(root, "TASKS.md", text)
    write(root, "AGENTS.md", "Queue: `TASKS.md`.\n")
    if origin is not None:
        git(root, "init", "-q")
        git(root, "add", ".")
        git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "Initial project")
        git(root, "remote", "add", "origin", origin)
    return root


@pytest.fixture
def world(tmp_path):
    db = tmp_path / "state/buildbible.db"
    service = ProjectService(ProjectStore(DatabaseManager(db)))
    return db, service, tmp_path / "companion"


def test_a_silent_git_is_told_not_taken_for_another_project(tmp_path, world, monkeypatch):
    """A busy computer: Git does not answer in time. That is neither «another project» nor «no address»."""
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    module = importlib.import_module("buildbible.onboarding.relink")
    real = subprocess.run

    def silent(argv, **kwargs):
        if "protocol.allow=never" in argv:
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return real(argv, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(module.subprocess, "run", silent)
        with pytest.raises(ValueError, match="Git не ответил"):
            adopt_project(old, companion, project_id="busy", db_path=db)
    assert not companion.exists(), "nothing half-known is written down"
    with pytest.raises(ProjectNotFoundError):
        service.get_project("busy")
    adopt_project(old, companion, project_id="busy", db_path=db)
    new = tmp_path / "moved"
    old.rename(new)
    kept = hashes(companion)
    with monkeypatch.context() as patch:
        patch.setattr(module.subprocess, "run", silent)
        with pytest.raises(ValueError, match="Git не ответил"):
            relink("busy", new, db_path=db)
    assert hashes(companion) == kept
    relink("busy", new, db_path=db)
    assert Path(service.get_project("busy").sources[0].uri_or_path) == new


def test_old_folder_gone_preserves_identity_history_and_private_sources(tmp_path, world):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    write(old, ".docs/README.md", "# Private project documentation\n")
    external = tmp_path / "outside-notes"
    write(external, "README.md", "# Separate private documentation\n")
    adopt_project(old, companion, project_id="stable", private_paths=[external], db_path=db)
    identity = service.get_project("stable").metadata["product_identity"]
    assert identity["origin"] == ORIGIN and identity["head"] == git(old, "rev-parse", "HEAD")
    note = ch.record_owner_event(companion, "note", "T1", "Keep the existing history")
    write(companion, "route/plan.json", '{"preserve":"route"}')
    write(companion, "studio/appearance.json", '{"emoji":"📦"}')
    kept = {name: hashes(companion / name) for name in ("route", "studio", "onboarding")}
    new = tmp_path / "moved"
    old.rename(new)
    write(new, "TASKS.md", "- [ ] **T2 Work after relocation.**\n")
    before = hashes(new)
    result = relink("stable", new, db_path=db)
    state = service.get_project("stable")
    sources = {source.source_id: source for source in state.sources}
    assert Path(state.root_path) == companion
    assert Path(sources["product"].uri_or_path) == new
    assert Path(sources["private_1"].uri_or_path) == new / ".docs"
    assert Path(sources["private_extra_1"].uri_or_path) == external
    assert Path(sources["product"].checkouts[0].local_path) == new
    assert hashes(new) == before
    assert kept == {name: hashes(companion / name) for name in kept}
    assert build_brief(companion)["queue"]["items"][0]["id"] == "T2"
    events = ch.read_events(companion)
    assert events[0] == note and events[-1]["kind"] == "product_moved"
    assert events[-1]["old"] == str(old).replace("\\", "/")
    assert events[-1]["new"] == result["new"] and events[-1]["by"] == "owner"


@pytest.mark.parametrize("failure", ["origin", "history", "missing_origin", "not_git"])
def test_git_identity_cannot_be_bypassed_by_confirmation(tmp_path, world, failure):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    if failure == "history":
        product(new, origin=ORIGIN, text="- [ ] **T9 A different repository.**\n")
    elif failure == "not_git":
        product(new)
    else:
        shutil.copytree(old, new)
        git(new, "remote", "set-url", "origin", "https://example.invalid/other/project.git")
        if failure == "missing_origin":
            git(new, "remote", "remove", "origin")
    before, product_before = hashes(companion), hashes(new)
    with pytest.raises(ValueError):
        relink("original", new, confirm_no_git=True, db_path=db)
    assert hashes(companion) == before and hashes(new) == product_before


def test_same_basename_is_not_a_refresh_of_another_product(tmp_path, world):
    db, service, companion = world
    first, second = product(tmp_path / "first/example"), product(tmp_path / "second/example")
    adopt_project(first, companion, db_path=db)
    before = hashes(companion)
    with pytest.raises(AdoptError):
        adopt_project(second, companion, db_path=db)
    assert hashes(companion) == before
    assert ch.source_path(companion, "product") == first


def test_sibling_folders_do_not_inherit_the_parent_git_repository(tmp_path, world):
    db, service, companion = world
    parent = product(tmp_path / "parent", origin=ORIGIN)
    first, second = product(parent / "first"), product(parent / "second")
    adopt_project(first, companion, db_path=db)
    assert service.get_project("first").metadata["product_identity"]["is_repository"] is False
    with pytest.raises(ValueError, match="подтверд|подтверж"):
        relink("first", second, db_path=db)
    assert relink("first", second, confirm_no_git=True, db_path=db)["verified"].startswith("по подтверждению")


@pytest.mark.parametrize("old_exists", [True, False])
def test_legacy_git_requires_a_proven_original_root(tmp_path, world, old_exists):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    adopt_project(old, companion, db_path=db)
    meta = companion / ".buildbible/project.json"
    data = json.loads(meta.read_bytes())
    data["metadata"].pop("product_identity", None)
    meta.write_text(json.dumps(data), encoding="utf-8")
    new = tmp_path / "new"
    shutil.copytree(old, new)
    if old_exists:
        assert "общий коммит" in relink("original", new, db_path=db)["verified"]
    else:
        said = "onexc" if sys.version_info >= (3, 12) else "onerror"
        shutil.rmtree(old, **{said: lambda fn, path, _e: (os.chmod(path, 0o700), fn(path))})  # read-only git objects on Windows
        before = hashes(companion)
        with pytest.raises(ValueError, match="[Сс]тар|[Кк]орн"):
            relink("original", new, confirm_no_git=True, db_path=db)
        assert hashes(companion) == before


def test_concurrent_metadata_edit_is_kept_without_false_event(tmp_path, world, monkeypatch):
    db, service, companion = world
    old = product(tmp_path / "original")
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    old.rename(new)
    meta = companion / ".buildbible/project.json"
    store_module = importlib.import_module("buildbible.storage.project_store")
    actual_write = store_module.atomic_write_file_cas

    def concurrent_write(path, content, *args, **kwargs):
        if Path(path) == meta:
            changed = json.loads(meta.read_bytes())
            changed["metadata"]["concurrent_note"] = "keep me"
            actual_write(meta, json.dumps(changed))
        return actual_write(path, content, *args, **kwargs)

    monkeypatch.setattr(store_module, "atomic_write_file_cas", concurrent_write)
    with pytest.raises(OptimisticLockError):
        relink("original", new, confirm_no_git=True, db_path=db)
    assert ch.source_path(companion, "product") == old
    assert json.loads(meta.read_bytes())["metadata"]["concurrent_note"] == "keep me"
    assert ch.read_events(companion) == []


@pytest.mark.parametrize("partial_write", [False, True])
@pytest.mark.parametrize("previous_event", [False, True])
def test_failed_event_rolls_back_exact_metadata(tmp_path, world, monkeypatch, partial_write, previous_event):
    db, service, companion = world
    old = product(tmp_path / "original")
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    old.rename(new)
    meta = companion / ".buildbible/project.json"
    before = meta.read_bytes()
    if previous_event:
        ch.record_owner_event(companion, "note", None, "A note before relocation")
    events_before = ch.read_events(companion)
    with service.project_store.db_manager.get_connection() as conn:
        conn.execute("UPDATE projects_index SET updated_at = '2000-01-01 00:00:00' WHERE project_id = 'original'")
        conn.commit()
        index_before = dict(conn.execute("SELECT * FROM projects_index WHERE project_id = 'original'").fetchone())

    def fail_append(*args, **kwargs):
        if partial_write:
            journal = companion / "events/events.jsonl"
            with journal.open("ab") as stream:
                stream.write(b'{"id":"unfinished-event"')
        raise OSError("Simulated journal write failure")

    monkeypatch.setattr(ch, "_append_locked", fail_append)
    with pytest.raises(OSError, match="Simulated"):
        relink("original", new, confirm_no_git=True, db_path=db)
    assert meta.read_bytes() == before and ch.read_events(companion) == events_before
    assert ch.journal_errors(companion) == []
    with service.project_store.db_manager.get_connection() as conn:
        assert dict(conn.execute("SELECT * FROM projects_index WHERE project_id = 'original'").fetchone()) == index_before


def test_stale_adopt_cannot_undo_relink_during_observation(tmp_path, world, monkeypatch):
    db, service, companion = world
    old = product(tmp_path / "original")
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    shutil.copytree(old, new)
    before = hashes(companion / "onboarding")
    adoption = importlib.import_module("buildbible.onboarding.adopt")
    observe = adoption.observe_project

    def concurrent_move(path):
        report = observe(path)
        relink("original", new, confirm_no_git=True, db_path=db)
        return report

    monkeypatch.setattr(adoption, "observe_project", concurrent_move)
    with pytest.raises(OptimisticLockError):
        adopt_project(old, companion, db_path=db)
    assert ch.source_path(companion, "product") == new
    assert hashes(companion / "onboarding") == before
    assert [event["kind"] for event in ch.read_events(companion)] == ["product_moved"]


def directory_link(link, target):
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("linked_part", ["product", "parent", "journal", "metadata", "git"])
def test_linked_paths_are_rejected_before_product_or_journal_writes(tmp_path, world, linked_part):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN if linked_part == "git" else None)
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    old.rename(new)
    destination = new
    if linked_part == "product":
        destination = tmp_path / "linked"
        directory_link(destination, new)
    elif linked_part == "parent":
        directory_link(tmp_path / "linked-parent", tmp_path)
        destination = tmp_path / "linked-parent/new"
    elif linked_part == "journal":
        directory_link(companion / "events", new)
    elif linked_part == "metadata":
        (companion / ".buildbible").rename(tmp_path / "metadata")
        directory_link(companion / ".buildbible", tmp_path / "metadata")
    else:
        (new / ".git").rename(tmp_path / "git-metadata")
        directory_link(new / ".git", tmp_path / "git-metadata")
    before = hashes(new)
    with pytest.raises(ValueError):
        relink("original", destination, confirm_no_git=True, db_path=db)
    assert hashes(new) == before


def test_corrupt_journal_refuses_move_before_any_metadata_change(tmp_path, world):
    db, service, companion = world
    old = product(tmp_path / "original")
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    old.rename(new)
    write(companion, "events/events.jsonl", "{broken\n")
    before = hashes(companion)
    with pytest.raises(ValueError, match="[Жж]урнал"):
        relink("original", new, confirm_no_git=True, db_path=db)
    assert hashes(companion) == before


def test_inherited_git_routing_does_not_select_another_repository(tmp_path, world, monkeypatch):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    foreign = product(tmp_path / "foreign", origin="https://example.invalid/unrelated/other.git")
    expected_head = git(old, "rev-parse", "HEAD")
    with monkeypatch.context() as patch:
        patch.setenv("GIT_DIR", str(foreign / ".git"))
        patch.setenv("GIT_WORK_TREE", str(foreign))
        # On Windows restoring an inherited empty value through os.putenv can
        # unset it for child processes. Append a pair instead of overwriting one.
        slot = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
        patch.setenv(f"GIT_CONFIG_KEY_{slot}", "remote.origin.url")
        patch.setenv(f"GIT_CONFIG_VALUE_{slot}", "https://example.invalid/injected.git")
        patch.setenv("GIT_CONFIG_COUNT", str(slot + 1))
        adopt_project(old, companion, db_path=db)
        identity = service.get_project("original").metadata["product_identity"]
        assert identity["origin"] == ORIGIN and identity["head"] == expected_head
        report = json.loads((companion / "onboarding/observe.json").read_bytes())
        assert report["project"]["git"]["head"] == expected_head
        assert report["project"]["git"]["remotes"] == [ORIGIN]
        new = tmp_path / "new"
        old.rename(new)
        before = hashes(new), hashes(foreign)
        assert "общий коммит" in relink("original", new, db_path=db)["verified"]
        assert (hashes(new), hashes(foreign)) == before
    # Git must still parse the actual inherited environment after the test.
    subprocess.run(["git", "config", "--list", "--name-only"], cwd=tmp_path,
                   check=True, stdout=subprocess.DEVNULL)


def test_ambiguous_origin_is_not_silently_reduced_to_its_last_value(tmp_path, world):
    db, service, companion = world
    old = product(tmp_path / "original", origin=ORIGIN)
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    shutil.copytree(old, new)
    git(new, "config", "remote.origin.url", "https://example.invalid/another/project.git")
    git(new, "config", "--add", "remote.origin.url", ORIGIN)
    before = hashes(companion)
    with pytest.raises(ValueError, match="origin"):
        relink("original", new, db_path=db)
    assert hashes(companion) == before


@pytest.mark.parametrize("module_name", ["relink", "observe"])
def test_git_transport_deny_cannot_be_overridden_by_config(tmp_path, monkeypatch, module_name):
    local = product(tmp_path / "local", origin=ORIGIN)
    remote = product(tmp_path / "remote", origin=ORIGIN)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    module = importlib.import_module("buildbible.onboarding." + module_name)
    before = hashes(remote)
    # A local transport proves the deny without opening a network connection.
    assert module._git(local, "-c", "protocol.file.allow=always", "ls-remote", remote.as_uri()) is None
    assert hashes(remote) == before


def test_event_failure_preserves_concurrent_metadata_and_added_source(tmp_path, world, monkeypatch):
    db, service, companion = world
    old = product(tmp_path / "original")
    adopt_project(old, companion, db_path=db)
    new = tmp_path / "new"
    old.rename(new)
    extra = tmp_path / "separate-notes"
    write(extra, "README.md", "# Separate notes\n")

    def edit_then_fail(*args, **kwargs):
        changed = service.get_project("original")
        changed.metadata["concurrent_note"] = "keep this note"
        changed.sources.append(Source(source_id="extra", project_id=changed.id, name="Extra notes",
                                      type="doc_dir", uri_or_path=str(extra)))
        service.project_store.save_project(changed)
        raise OSError("Simulated journal failure after another writer")

    monkeypatch.setattr(ch, "_append_locked", edit_then_fail)
    with pytest.raises(OSError, match="Simulated journal failure"):
        relink("original", new, confirm_no_git=True, db_path=db)
    changed = service.get_project("original")
    assert ch.source_path(companion, "product") == old
    assert changed.metadata["concurrent_note"] == "keep this note"
    assert next(s.uri_or_path for s in changed.sources if s.source_id == "extra") == str(extra)
    assert ch.read_events(companion) == []


def test_metadata_only_save_cannot_change_indexed_fields(tmp_path, world):
    db, service, companion = world
    original = product(tmp_path / "original")
    adopt_project(original, companion, db_path=db)
    before = (companion / ".buildbible/project.json").read_bytes()
    changed = service.get_project("original")
    changed.name = "A changed name"
    with pytest.raises(ValueError, match="index"):
        service.project_store.save_project(changed, write_index=False)
    assert (companion / ".buildbible/project.json").read_bytes() == before
    service.project_store.save_project(changed)
    with service.project_store.db_manager.get_connection() as conn:
        assert conn.execute("SELECT name FROM projects_index WHERE project_id = 'original'").fetchone()["name"] == changed.name


def test_repeat_adopt_cannot_write_through_linked_onboarding_into_product(tmp_path, world):
    db, service, companion = world
    original = product(tmp_path / "original")
    adopt_project(original, companion, db_path=db)
    shutil.rmtree(companion / "onboarding")
    directory_link(companion / "onboarding", original)
    before = hashes(original)
    metadata_before = (companion / ".buildbible/project.json").read_bytes()
    with pytest.raises(ValueError):
        adopt_project(original, companion, db_path=db)
    assert hashes(original) == before
    assert (companion / ".buildbible/project.json").read_bytes() == metadata_before


if os.name != "nt":  # File symlinks require privileges on Windows; junctions above do not.
    @pytest.mark.parametrize("target", ["onboarding/observe.json", "onboarding/mapping.proposed.json", "README.md"])
    def test_repeat_adopt_cannot_follow_a_linked_output_file(tmp_path, world, target):
        db, service, companion = world
        original = product(tmp_path / "original")
        adopt_project(original, companion, db_path=db)
        path = companion / target
        path.unlink(missing_ok=True)
        path.symlink_to(original / "injected.json")
        before = hashes(original)
        metadata_before = (companion / ".buildbible/project.json").read_bytes()
        with pytest.raises(ValueError):
            adopt_project(original, companion, db_path=db)
        assert hashes(original) == before
        assert (companion / ".buildbible/project.json").read_bytes() == metadata_before


@pytest.mark.parametrize("origin", [ORIGIN, None])
def test_product_moved_out_from_behind_a_junction_relinks_to_the_real_folder(tmp_path, world, origin):
    # The owner moved a product into a new root and left a junction at the old place.
    db, service, companion = world
    old = product(tmp_path / "original", origin=origin)
    adopt_project(old, companion, project_id="moved", db_path=db)
    real = tmp_path / "root/original"
    real.parent.mkdir()
    old.rename(real)
    directory_link(old, real)
    before = hashes(real)
    result = relink("moved", real, confirm_no_git=origin is None, db_path=db)
    source = next(s for s in service.get_project("moved").sources if s.source_id == "product")
    assert Path(source.uri_or_path) == real and hashes(real) == before
    assert result["old"] == str(old).replace("\\", "/")
    assert ("общий коммит" in result["verified"]) == (origin is not None)
    # The new folder itself still may not be reached through a link.
    with pytest.raises(ValueError, match="junction"):
        relink("moved", old, confirm_no_git=True, db_path=db)
