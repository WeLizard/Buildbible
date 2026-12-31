"""BB-50: the workbench job contract — assets at revisions, preview, apply with CAS, undo.

The operation here is a neutral test operation: the contract must not depend on any domain.
"""
import hashlib
import json
import threading
import time

import pytest
from pydantic import BaseModel, Field

from buildbible.onboarding import jobs
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import pending, read_events, render_changes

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


def test_a_file_asked_for_again_is_the_same_asset_until_it_changes(project):
    product, companion = project
    first = jobs.import_asset(companion, "owner", "skin", "product", "art/skin.bin", reuse=True)
    again = jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)
    assert again == first and [a["asset"] for a in jobs.list_assets(companion)] == ["skin"]
    (product / "art" / "skin.bin").write_bytes(b"\x09")
    changed = jobs.import_asset(companion, "owner", "skin-2", "product", "art/skin.bin", reuse=True)
    assert changed["asset"] == "skin-2" and changed["sha"] != first["sha"]
    assert jobs.import_asset(companion, "owner", "skin-3", "product", "art/skin.bin")["asset"] == "skin-3", "a copy is made when it is asked for"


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
