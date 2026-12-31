"""BB-50: the workbench job contract — assets at revisions, preview, apply with CAS, undo.

The operation here is a neutral test operation: the contract must not depend on any domain.
"""
import hashlib
import json
import os
import shutil
import threading
import time

import pytest
from pydantic import BaseModel, Field

from buildbible.onboarding import jobs
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import pending, read_events, render_changes
from buildbible.onboarding.copies import behind, old_inputs, with_news

CALLS = []


class Shift(BaseModel):
    by: int = Field(ge=1, le=255)


def _shift(inputs, params, out):
    CALLS.append(params.by)
    data = inputs["source"].read_bytes()
    target = out / inputs["source"].name
    target.write_bytes(bytes((b + params.by) % 256 for b in data))
    return {"result": target}


def _vandal(inputs, params, out):
    inputs["source"].write_bytes(b"damaged")  # a faulty operation: must not reach stored revisions
    raise RuntimeError("operation crashed")


@pytest.fixture(autouse=True)
def operations():
    CALLS.clear()
    jobs.register(jobs.Operation("shift", "Сдвиг байтов", ["source"], Shift, _shift, ["result"]))
    jobs.register(jobs.Operation("vandal", "Сломанная операция", ["source"], Shift, _vandal, ["result"]))
    yield
    jobs.OPERATIONS.pop("shift", None)
    jobs.OPERATIONS.pop("vandal", None)


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def project(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Поправить текстуру.**\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_a_tool_that_can_run_nothing_says_why_in_the_menu():
    broken = lambda: "Программа не найдена"  # noqa: E731
    jobs.register(jobs.Operation("cut-off", "Не запустится", ["source"], Shift, _shift, ["result"], problem=broken))
    jobs.register_tool(jobs.Tool(id="half-ready", title="Наполовину", about="", operations=["cut-off", "shift"]))
    jobs.register_tool(jobs.Tool(id="not-ready", title="Не готов", about="", operations=["cut-off"]))
    try:
        said = {t["id"]: t["problem"] for t in jobs.describe_tools()}
        assert said["not-ready"] == "Программа не найдена" and said["half-ready"] is None
        # what the panel has already found out is taken from there
        told = [{"id": "cut-off", "problem": None}]
        assert {t["id"]: t["problem"] for t in jobs.describe_tools(operations=told)}["not-ready"] is None
    finally:
        for name in ("half-ready", "not-ready"):
            jobs.TOOLS.pop(name, None)
        jobs.OPERATIONS.pop("cut-off", None)


def test_a_slow_check_of_readiness_does_not_hold_the_panel_and_a_start_looks_again(monkeypatch):
    monkeypatch.setattr(jobs, "SLOW_CHECK", 0.05)
    says, asked = ["программа выключена"], []

    def slow():
        asked.append(1)
        time.sleep(0.1)
        return says[0]

    def registered():  # a module registers its operations again at every request of the panel
        return jobs.Operation("slow-check", "Долго спрашивает", ["source"], Shift, _shift, ["result"], problem=lambda: slow())

    op = registered()
    try:
        assert jobs._problem(op) == "программа выключена" and len(asked) == 1
        says[0] = None  # the owner has started the program
        op = registered()
        assert jobs._problem(op) == "программа выключена", "the panel gets the last answer without waiting"
        deadline = time.monotonic() + 10
        while jobs._problem(op) is not None:  # …and the new one a moment later, by itself
            assert time.monotonic() < deadline
            time.sleep(0.02)
        says[0] = "снова выключена"
        assert jobs._problem(op, fresh=True) == "снова выключена", "a start never trusts a kept answer"
        monkeypatch.setattr(jobs, "KEEP_SLOW", 0.0)
        says[0] = None
        assert jobs._problem(op) is None, "an old answer is not told"
        monkeypatch.setattr(jobs, "KEEP_SLOW", 30.0)
        op.problem = lambda: "другая проверка"
        assert jobs._problem(op) == "другая проверка", "the answer of a check that is no more is dropped"
    finally:
        jobs._SLOW.pop("slow-check", None)


def test_a_file_asked_for_again_is_the_same_asset_and_its_next_version_when_it_has_changed(project):
    product, companion = project
    first = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin", reuse=True)
    again = jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)
    assert again == first and [a["asset"] for a in jobs.list_assets(companion)] == ["skin"]
    (product / "art" / "skin.bin").write_bytes(b"\x09")
    changed = jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)
    assert changed["asset"] == "skin" and changed["sha"] != first["sha"] and changed["can_undo"]
    assert [a["asset"] for a in jobs.list_assets(companion)] == ["skin"], "no second copy under a number is left behind"
    assert jobs.import_asset(companion, "owner", "skin-3", "product", "art/skin.bin")["asset"] == "skin-3", "a copy is made when it is asked for"


def test_the_name_of_a_copy_brings_the_new_content_of_its_own_file_only(project):
    product, companion = project
    (product / "art" / "other.bin").write_bytes(b"\x07")
    first = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")
    with pytest.raises(jobs.Conflict, match="не менялся"):
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")
    (product / "art" / "skin.bin").write_bytes(b"\x09\x09")
    with pytest.raises(jobs.Conflict):  # the name belongs to a copy of another file
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/other.bin")
    fresh = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")
    assert (companion / fresh["file"]).read_bytes() == b"\x09\x09"
    assert [e["action"] for e in fresh["log"]] == ["import", "import"]
    back = jobs.undo(companion, "owner", "skin", fresh["sha"])
    assert back["sha"] == first["sha"]
    with pytest.raises(jobs.Conflict):  # the owner has put it back: an agent does not push it forward again
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")
    assert jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"] == fresh["sha"]


@pytest.mark.parametrize("changed", [False, True])
def test_a_copy_called_by_its_name_follows_its_file_to_another_folder(project, changed):
    product, companion = project
    old, new = product / "art" / "skin.bin", product / "art" / "final" / "skin.bin"
    first = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")
    new.parent.mkdir()
    new.write_bytes(b"\x09\x09" if changed else old.read_bytes())
    with pytest.raises(jobs.Conflict, match="занято"):  # the old file is still there: these are two files
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/final/skin.bin")
    old.unlink()
    (new.parent / "other.bin").write_bytes(b"\x07")
    with pytest.raises(jobs.Conflict, match="занято"):  # a file of another name is another file
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/final/other.bin")
    now = jobs.import_asset(companion, "agent:a", "skin", "product", "art/final/skin.bin")
    assert (now["sha"] != first["sha"]) == now["can_undo"] == changed, "the same content is no new version"
    assert jobs.copied_from(companion, now["file"]) == "product:art/final/skin.bin"
    assert behind(companion, now) is None
    new.write_bytes(b"\x0a\x0b\x0c")
    assert behind(companion, now) == {"source": "product", "path": "art/final/skin.bin"}
    jobs.import_asset(companion, "agent:a", "skin", "product", "art/final/skin.bin")
    with pytest.raises(jobs.Conflict, match="не менялся"):
        jobs.import_asset(companion, "agent:a", "skin", "product", "art/final/skin.bin")


def test_a_copy_somebody_has_worked_on_is_not_replaced_by_its_file(project):
    product, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    job = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 1})
    worked = jobs.apply(companion, "owner", job["id"], "result", "skin", original)
    (product / "art" / "skin.bin").write_bytes(b"\x09\x09")
    assert with_news(companion, jobs.list_assets(companion))[0].get("behind") is None, "his work is not called old"
    with pytest.raises(jobs.Conflict):
        jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")
    assert jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)["asset"] == "skin-2"
    assert jobs.asset_state(companion, "skin")["sha"] == worked["sha"]


def test_throwing_away_an_old_version_does_not_stop_the_news(project):
    product, companion = project
    source, news = product / "art" / "skin.bin", lambda: with_news(companion, jobs.list_assets(companion))[0].get("behind")
    old = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["sha"]
    source.write_bytes(b"\x05\x05")
    new = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["sha"]
    before = jobs.leaving(companion, "skin", [old])
    shutil.rmtree(companion / "assets" / "skin" / "revs" / old)
    jobs.leave_versions(companion, "owner", before)
    assert jobs.asset_state(companion, "skin")["log"][-1]["action"] == "binned"
    source.write_bytes(b"\x06\x06\x06")
    assert news() == {"source": "product", "path": "art/skin.bin"}
    assert jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["sha"] not in (old, new)
    assert news() is None


def test_a_copy_remembers_its_file_though_the_same_content_was_first_a_result(project):
    product, companion = project
    source, news = product / "art" / "skin.bin", lambda: with_news(companion, jobs.list_assets(companion))[0].get("behind")
    first = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    job = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{first}"}, {"by": 1})
    made = jobs.apply(companion, "owner", job["id"], "result", "skin", first)
    jobs.undo(companion, "owner", "skin", made["sha"])
    source.write_bytes((companion / made["file"]).read_bytes())  # the owner has saved the result into the project
    assert news() is None, "put back by the owner"
    assert jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"] == made["sha"]
    assert news() is None
    source.write_bytes(b"\x07\x07\x07\x07\x07")
    assert news() == {"source": "product", "path": "art/skin.bin"}
    assert jobs.import_asset(companion, "agent:a", "skin-2", "product", "art/skin.bin", reuse=True)["asset"] == "skin"


def test_a_refused_file_leaves_no_version_behind(project):
    product, companion = project
    (product / "art" / "other.bin").write_bytes(b"\x07")
    held = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    with pytest.raises(jobs.Conflict, match="занято"):
        jobs.import_asset(companion, "owner", "skin", "product", "art/other.bin")
    with pytest.raises(jobs.Conflict):
        jobs.add_asset_file(companion, "owner", "skin", "other.bin", product / "art" / "other.bin")
    with pytest.raises(jobs.Conflict):
        jobs.add_asset_bytes(companion, "owner", "skin", "other.bin", b"\x08", expected="0" * 64)
    assert [p.name for p in (companion / "assets" / "skin" / "revs").iterdir()] == [held]


def test_a_copy_put_back_by_the_owner_moves_only_when_it_is_called_by_name(project):
    product, companion = project
    source = product / "art" / "skin.bin"
    first = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    source.write_bytes(b"\x05\x05")
    jobs.undo(companion, "owner", "skin", jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"])
    source.write_bytes(b"\x06\x06\x06")
    other = jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)
    assert other["asset"] == "skin-2" and jobs.asset_state(companion, "skin")["sha"] == first
    assert jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"] == other["sha"]


def test_an_older_file_put_in_place_of_the_copied_one_is_noticed(project):
    product, companion = project
    source = product / "art" / "skin.bin"
    jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")
    source.write_bytes(b"\x03\x02\x01")  # of the same size, with the hour of long ago
    os.utime(source, (1_000_000_000, 1_000_000_000))
    assert with_news(companion, jobs.list_assets(companion))[0].get("behind")


def test_a_copy_taken_before_the_log_kept_its_file_is_followed_too(project):
    product, companion = project
    source, state = product / "art" / "skin.bin", companion / "assets" / "skin" / "current.json"
    jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")
    was = json.loads(state.read_text(encoding="utf-8"))
    was["log"] = [{k: v for k, v in e.items() if k not in ("origin", "file")} for e in was["log"]]
    state.write_text(json.dumps(was), encoding="utf-8")
    assert "behind" not in with_news(companion, jobs.list_assets(companion))[0]
    source.write_bytes(b"\x05\x05")
    assert with_news(companion, jobs.list_assets(companion))[0]["behind"] == {"source": "product", "path": "art/skin.bin"}
    assert jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["can_undo"]


def test_a_copy_that_has_fallen_behind_its_file_is_told_until_it_is_renewed(project):
    product, companion = project
    source, row = product / "art" / "skin.bin", lambda: with_news(companion, jobs.list_assets(companion))[0]
    old = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["sha"]
    assert "behind" not in row() and old_inputs(companion, {"source": f"skin@{old}"}) == []
    later = time.time() + 60
    os.utime(source, (later, later))
    assert "behind" not in row(), "touched, but the same"
    source.write_bytes(b"\x03\x02\x01")  # of the same size
    os.utime(source, (later + 1, later + 1))
    assert row()["behind"] == {"source": "product", "path": "art/skin.bin"}
    said = old_inputs(companion, {"source": f"skin@{old}", "mask": "job:j-1/out@" + "0" * 64})
    assert len(said) == 1 and 'import_asset(asset="skin", path="art/skin.bin", source="product")' in said[0]
    fresh = jobs.import_asset(companion, "agent:a", "skin", "product", "art/skin.bin")["sha"]
    assert "behind" not in row() and old_inputs(companion, {"source": f"skin@{fresh}"}) == []
    assert old_inputs(companion, {"source": f"skin@{old}"}) == [], "an older version asked for on purpose"
    source.unlink()
    assert "behind" not in row()


def test_preview_apply_undo_and_the_product_stays_untouched(project):
    product, companion = project
    before = _snapshot(product)
    asset = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin", task="T1")
    original = asset["sha"]
    assert (companion / asset["file"]).read_bytes() == b"\x01\x02\x03"

    job = jobs.start_job(companion, "agent:claude", "shift", {"source": f"skin@{original}"}, {"by": 1}, task="T1")
    assert job["status"] == "preview" and job["by"] == "agent:claude"
    assert (companion / "jobs" / job["id"] / job["outputs"]["result"]["file"]).read_bytes() == b"\x02\x03\x04"
    assert jobs.asset_state(companion, "skin")["sha"] == original, "a preview never changes the asset"

    applied = jobs.apply(companion, "owner", job["id"], "result", "skin", expected=original)
    assert (companion / applied["file"]).read_bytes() == b"\x02\x03\x04" and applied["can_undo"]
    assert jobs.job_state(companion, job["id"])["applied"][0]["asset"] == "skin"

    undone = jobs.undo(companion, "owner", "skin", expected=applied["sha"])
    assert undone["sha"] == original and not undone["can_undo"]
    assert (companion / "assets" / "skin" / "revs" / applied["sha"]).is_dir(), "an undone revision stays stored"
    assert [e["action"] for e in undone["log"]] == ["import", "apply", "undo"]
    assert _snapshot(product) == before, "nothing is written into the product"


def test_stale_apply_is_a_conflict_and_changes_nothing(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    first = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 1})
    second = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 2})
    applied = jobs.apply(companion, "owner", first["id"], "result", "skin", expected=original)
    with pytest.raises(jobs.Conflict):
        jobs.apply(companion, "agent:claude", second["id"], "result", "skin", expected=original)
    assert jobs.asset_state(companion, "skin")["sha"] == applied["sha"]
    with pytest.raises(jobs.Conflict):
        jobs.undo(companion, "owner", "skin", expected=original)


def test_concurrent_applies_on_one_revision_let_exactly_one_through(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    started = [jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": n})
               for n in range(1, 7)]
    outcomes, barrier = [], threading.Barrier(len(started))

    def go(job):
        barrier.wait()
        try:
            jobs.apply(companion, "owner", job["id"], "result", "skin", expected=original)
            outcomes.append("ok")
        except jobs.Conflict:
            outcomes.append("conflict")

    threads = [threading.Thread(target=go, args=(j,)) for j in started]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["conflict"] * 5 + ["ok"]
    assert len(json.loads((companion / "assets/skin/current.json").read_text(encoding="utf-8"))["stack"]) == 2


def test_the_same_request_with_a_key_runs_once(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    a = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 3}, key="k1")
    b = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 3}, key="k1")
    assert a["id"] == b["id"] and CALLS == [3], "a repeated request after a lost reply does not run again"
    assert sum(e["kind"] == "job_started" for e in read_events(companion)) == 1


def test_failures_are_reported_and_stored_revisions_survive(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    job = jobs.start_job(companion, "owner", "vandal", {"source": f"skin@{original}"}, {"by": 1})
    assert job["status"] == "failed" and "operation crashed" in job["error"]
    stored = companion / jobs.asset_state(companion, "skin")["file"]
    assert stored.read_bytes() == b"\x01\x02\x03", "the operation only got a copy"
    with pytest.raises(ValueError):
        jobs.apply(companion, "owner", job["id"], "result", "skin", expected=original)


def test_bad_requests_are_refused_before_anything_is_written(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    for call in (
        lambda: jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 0}),
        lambda: jobs.start_job(companion, "owner", "shift", {"source": f"skin@{'0' * 64}"}, {"by": 1}),
        lambda: jobs.start_job(companion, "owner", "shift", {}, {"by": 1}),
        lambda: jobs.start_job(companion, "owner", "nope", {"source": f"skin@{original}"}, {}),
        lambda: jobs.start_job(companion, "someone", "shift", {"source": f"skin@{original}"}, {"by": 1}),
        lambda: jobs.import_asset(companion, "owner", "x", "product", "../outside.bin"),
        lambda: jobs.import_asset(companion, "owner", "../x", "product", "art/skin.bin"),
        lambda: jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin"),  # exists already
    ):
        with pytest.raises(ValueError):
            call()
    assert not (companion / "jobs").exists()


def test_agents_learn_about_workbench_changes_with_the_author(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin", task="T1")["sha"]
    job = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 1}, task="T1")
    jobs.apply(companion, "owner", job["id"], "result", "skin", expected=original)
    text = render_changes(pending(companion, "codex"), "codex")
    assert "результат применён к файлу `T1` (владелец)" in text
    assert "готов предпросмотр" in text


def test_operations_load_from_the_workbench_package_without_failing_on_one_module(monkeypatch, tmp_path):
    import sys
    pkg = tmp_path / "wb"
    pkg.mkdir()
    (pkg / "good.py").write_text(
        "from pydantic import BaseModel\n"
        "from buildbible.onboarding import jobs\n"
        "class P(BaseModel):\n    pass\n"
        "jobs.register(jobs.Operation('loaded-op', 'Загружено', ['a'], P, lambda i, p, o: {}, []))\n",
        encoding="utf-8")
    (pkg / "broken.py").write_text("import a_module_that_is_not_installed\n", encoding="utf-8")
    from buildbible.extensions import workbench
    monkeypatch.setattr(workbench, "__path__", [str(pkg)])
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        loaded = jobs.load_operations()
        assert "loaded-op" in loaded
        assert any("broken" in name for name in jobs.LOAD_ERRORS)
        assert [o["id"] for o in jobs.describe_operations() if o["id"] == "loaded-op"]
    finally:
        jobs.OPERATIONS.pop("loaded-op", None)
        jobs.LOAD_ERRORS.clear()
        for name in [n for n in sys.modules if n.startswith("buildbible.extensions.workbench.")]:
            sys.modules.pop(name)


def test_bytes_made_in_a_workbench_become_an_asset_and_its_next_revision(project):
    _, companion = project
    first = jobs.add_asset_bytes(companion, "owner", "skin-mask", "mask.png", b"\x00\xff", task="T1")
    with pytest.raises(jobs.Conflict):
        jobs.add_asset_bytes(companion, "owner", "skin-mask", "mask.png", b"\xff\xff")  # exists: say which revision
    second = jobs.add_asset_bytes(companion, "owner", "skin-mask", "mask.png", b"\xff\xff", expected=first["sha"])
    assert (companion / second["file"]).read_bytes() == b"\xff\xff" and second["can_undo"]
    assert not list((companion / "jobs").glob(".upload-*")), "no staging leftovers"
    for bad in ("", "..", "a\x00b"):
        with pytest.raises(ValueError):
            jobs.add_asset_bytes(companion, "owner", "m2", bad, b"x")


def test_jobs_are_listed_latest_first(project):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    ids = [jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": n})["id"]
           for n in (1, 2)]
    listed = jobs.list_jobs(companion)
    assert {j["id"] for j in listed} == set(ids) and all(j["status"] == "preview" for j in listed)
    assert listed[0]["at"] >= listed[1]["at"]


def test_a_list_of_jobs_leaves_long_parameters_to_the_job_itself(project, monkeypatch):
    """The screens ask for the list every few seconds: hand corrections of 250 KB in every job do not travel with it."""
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    job = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 1})["id"]
    path = companion / "jobs" / job / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["params"]["edits"] = {"keys": list(range(3000))}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    listed = jobs.list_jobs(companion)[0]
    assert listed["params"] == {"by": 1} and listed["params_left_out"] == ["edits"] and listed["status"] == "preview"
    assert jobs.job_state(companion, job)["params"]["edits"] == {"keys": list(range(3000))}
    real, read = jobs._read_json, []
    monkeypatch.setattr(jobs, "_read_json", lambda at, default: read.append(at.name) or real(at, default))
    assert jobs.list_jobs(companion)[0] == listed and "manifest.json" not in read, "an unchanged one is not read again"
    manifest["params"]["edits"] = {}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert jobs.list_jobs(companion)[0]["params"] == {"by": 1, "edits": {}}, "a changed one is"


def test_a_job_of_an_operation_that_is_gone_keeps_its_name(project, monkeypatch):
    _, companion = project
    original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
    asked = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{original}"}, {"by": 1})["id"]
    assert jobs.job_state(companion, asked)["operation_title"] == "Сдвиг байтов"
    jobs.OPERATIONS.pop("shift")
    monkeypatch.setitem(jobs.RETIRED, "shift", "Сдвиг байтов (убран)")
    assert jobs.job_state(companion, asked)["operation_title"] == "Сдвиг байтов (убран)"
    assert jobs.title_of("never-was") == "never-was"


def test_aba_content_cas_and_generation(project):
    """A → B → undo → A: by content a preview made on A still applies; with the generation
    the caller saw, it is refused — the caller has not seen what was decided since."""
    _, companion = project
    seen = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")
    old_preview = jobs.start_job(companion, "agent:claude", "shift", {"source": f"skin@{seen['sha']}"}, {"by": 7})
    other = jobs.start_job(companion, "owner", "shift", {"source": f"skin@{seen['sha']}"}, {"by": 1})
    b = jobs.apply(companion, "owner", other["id"], "result", "skin", expected=seen["sha"])
    back = jobs.undo(companion, "owner", "skin", expected=b["sha"])
    assert back["sha"] == seen["sha"] and back["generation"] == seen["generation"] + 2
    with pytest.raises(jobs.Conflict):
        jobs.apply(companion, "agent:claude", old_preview["id"], "result", "skin",
                   expected=seen["sha"], generation=seen["generation"])
    assert jobs.asset_state(companion, "skin")["sha"] == seen["sha"]
    applied = jobs.apply(companion, "agent:claude", old_preview["id"], "result", "skin", expected=seen["sha"])
    assert applied["sha"] != seen["sha"], "content-only CAS is the documented weaker guarantee"


def test_lost_track_of_remote_work_is_uncertain_not_failed(project):
    _, companion = project

    def handed_over(inputs, params, out):
        raise jobs.RemoteUncertain("no reply after 30 s", {"backend": "local-queue", "remote_id": "abc"})

    jobs.register(jobs.Operation("remote", "Внешняя работа", ["source"], Shift, handed_over, ["result"]))
    try:
        original = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin")["sha"]
        job = jobs.start_job(companion, "owner", "remote", {"source": f"skin@{original}"}, {"by": 1}, key="r1")
        assert job["status"] == "uncertain" and job["ticket"]["remote_id"] == "abc"
        again = jobs.start_job(companion, "owner", "remote", {"source": f"skin@{original}"}, {"by": 1}, key="r1")
        assert again["id"] == job["id"] and again["status"] == "uncertain", "the same request does not start a duplicate"
        with pytest.raises(ValueError):
            jobs.apply(companion, "owner", job["id"], "result", "skin", expected=original)
    finally:
        jobs.OPERATIONS.pop("remote", None)
