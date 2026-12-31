"""V-85: slots and engines from data, pipelines that stop at the owner's gates.

Everything here is neutral: a fake executor, a fake slot and a fake processing step. The core must run a
pipeline whose steps and engines exist only as files.
"""
import json
import threading
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

from buildbible.onboarding import changes, engines, jobs, pipelines
from buildbible.onboarding.adopt import adopt_project


class Nothing(BaseModel):
    pass


def _wait(predicate, timeout=20.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timeout: {what}")


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


SLOT = {"id": "tp-make", "title": "Сделать клип", "inputs": [], "optional": ["image"], "outputs": ["video"],
        "labels": {"video": "ролик"},
        "params": {"prompt": {"type": "string", "title": "Что", "min_length": 1},
                   "seed": {"type": "integer", "default": 1, "minimum": 0}}}
ENGINE_A = {"id": "tp-alpha", "title": "Альфа", "slot": "tp-make", "executor": "tp-fake", "body": {"tag": "A"}}
ENGINE_B = {"id": "tp-beta", "title": "Бета", "slot": "tp-make", "executor": "tp-fake", "body": {"tag": "B"}}
PIPELINE = {"id": "tp-flow", "title": "Клип → обработка",
            "inputs": {"image": {"title": "Кадр", "optional": True}},
            "params": {"prompt": {"type": "string", "title": "Что", "min_length": 1}},
            "steps": [{"id": "make", "title": "Клип", "operation": "tp-make",
                       "inputs": {"image": "input.image"}, "params": {"prompt": "{{prompt}}"},
                       "edit": ["engine", "seed", "prompt"]},
                      {"id": "post", "title": "Обработка", "operation": "tp-post",
                       "inputs": {"clip": "make.video"}}]}


def _fake_run(engine, settings, inputs, params, out):
    target = out / "clip.txt"
    target.write_text(f"{engine.body['tag']}|{params['prompt']}|{params['seed']}|{sorted(inputs)}", encoding="utf-8")
    return {"video": target}


def _post(inputs, params, out):
    target = out / "post.txt"
    target.write_text("post:" + inputs["clip"].read_text(encoding="utf-8"), encoding="utf-8")
    return {"motion": target}


@pytest.fixture
def pack(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    folder = tmp_path / "pack"
    _write(folder / "slots" / "tp-make.json", SLOT)
    _write(folder / "engines" / "tp-alpha.json", ENGINE_A)
    _write(folder / "engines" / "tp-beta.json", ENGINE_B)
    _write(folder / "pipelines" / "tp-flow.json", PIPELINE)
    engines.register_executor(engines.Executor("tp-fake", _fake_run, lambda engine, settings: None))
    jobs.register(jobs.Operation("tp-post", "Обработка", ["clip"], Nothing, _post, ["motion"], derives=True))
    yield folder
    for name in ("tp-make", "tp-post"):
        jobs.OPERATIONS.pop(name, None)
    for table in (engines.SLOTS, engines.ENGINES, engines.EXECUTORS, pipelines.PIPELINES):
        for key in [k for k in table if k.startswith("tp-")]:
            table.pop(key)


@pytest.fixture
def companion(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Клип.**\n", encoding="utf-8")
    (product / "art" / "frame.png").write_bytes(b"\x89PNG fake")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return companion


def _step(state, step_id):
    return next(s for s in state["steps"] if s["id"] == step_id)


def _settled(companion, run, step_id, count):
    def check():
        state = pipelines.run_state(companion, run)
        takes = _step(state, step_id)["takes"]
        if len(takes) >= count and takes[count - 1]["status"] not in pipelines.LIVE:
            return state
        return None
    return _wait(check, what=f"{step_id} take {count}")


def test_a_run_being_changed_and_the_workshops_being_loaded_do_not_wait_for_each_other(companion, tmp_path, monkeypatch):
    """Right after a start of the Studio one request changes a run and asks for an operation nobody loaded yet, while
    another request is loading the workshops: each held what the other waited for, and both stood for good."""
    monkeypatch.setattr(jobs, "_SCANNED", set())
    loaded = threading.Event()
    with pipelines._locked(companion):
        threading.Thread(target=lambda: (jobs.ensure_loaded(tmp_path / "state"), loaded.set()), daemon=True).start()
        assert loaded.wait(60), "the workshops load while a run is being changed"


def test_a_slot_with_engines_from_files_is_an_ordinary_operation(pack, companion):
    found = pipelines.register_pack(pack)
    assert found == {"slots": ["tp-make"], "engines": ["tp-alpha", "tp-beta"], "pipelines": ["tp-flow"]}
    op = jobs.OPERATIONS["tp-make"]
    assert op.optional == ["image"] and op.outputs == ["video"]
    schema = op.params.model_json_schema()
    assert schema["properties"]["engine"]["enum"] == ["tp-alpha", "tp-beta"]
    with pytest.raises(Exception):
        op.params(engine="tp-gamma", prompt="x")
    with pytest.raises(Exception):
        op.params(engine="tp-alpha", prompt="x", extra=1)

    state = jobs.start_job(companion, "owner", "tp-make", {}, {"engine": "tp-beta", "prompt": "кот", "seed": 5})
    assert state["status"] == "preview"
    file = companion / "jobs" / state["id"] / state["outputs"]["video"]["file"]
    assert file.read_text(encoding="utf-8") == "B|кот|5|[]"


def test_a_new_engine_is_one_more_file(pack):
    pipelines.register_pack(pack)
    _write(pack / "engines" / "tp-gamma.json", {**ENGINE_A, "id": "tp-gamma", "title": "Гамма"})
    pipelines.register_pack(pack)
    assert jobs.OPERATIONS["tp-make"].params.model_json_schema()["properties"]["engine"]["enum"] == [
        "tp-alpha", "tp-beta", "tp-gamma"]


def test_engines_without_executor_or_slot_say_why(pack):
    _write(pack / "engines" / "tp-lost.json", {**ENGINE_A, "id": "tp-lost", "slot": "tp-nowhere"})
    _write(pack / "engines" / "tp-alien.json", {**ENGINE_A, "id": "tp-alien", "executor": "tp-missing"})
    pipelines.register_pack(pack)
    assert any("tp-nowhere" in line for line in engines.orphans())
    slot = next(s for s in engines.describe() if s["id"] == "tp-make")
    alien = next(e for e in slot["engines"] if e["id"] == "tp-alien")
    assert "tp-missing" in alien["problem"]
    assert next(e for e in slot["engines"] if e["id"] == "tp-alpha")["problem"] is None


@pytest.mark.parametrize("change, words", [
    ({"steps": [{"id": "post", "operation": "tp-post", "inputs": {"clip": "make.video"}}]}, "выход прежнего шага"),
    ({"steps": [{"id": "make", "operation": "tp-make", "params": {"prompt": "{{nope}}"}}]}, "nope"),
    ({"steps": []}, "хотя бы один шаг"),
    ({"id": "Bad Id"}, "id конвейера"),
])
def test_a_broken_pipeline_file_is_refused_with_a_reason(change, words):
    with pytest.raises(ValueError, match=words):
        pipelines.parse({**PIPELINE, **change}, "tp-flow.json")


def test_a_run_stops_at_each_gate_and_only_approved_takes_go_on(pack, companion):
    pipelines.register_pack(pack)
    frame = jobs.import_asset(companion, "owner", "frame", "product", "art/frame.png")["sha"]
    run = pipelines.start_run(companion, "agent:tester", "tp-flow", {"image": f"frame@{frame}"}, {"prompt": "кот"})
    run_id = run["id"]

    state = _settled(companion, run_id, "make", 1)
    assert state["status"] == "review" and state["review"] == 1
    first = _step(state, "make")["takes"][0]
    assert first["status"] == "review" and first["params"] == {"prompt": "кот"}
    assert _step(state, "post")["takes"] == []  # nothing passes a gate by itself
    assert _step(state, "make")["labels"] == {"video": "ролик"}  # the gate names outputs in the owner's words

    with pytest.raises(ValueError, match="не правится"):
        pipelines.verdict(companion, run_id, "make", 1, "rejected", "нет", again=True, edits={"bogus": 1})
    state = pipelines.verdict(companion, run_id, "make", 1, "rejected", "кот без хвоста", again=True,
                              edits={"engine": "tp-beta", "seed": 7})
    rejected = _step(state, "make")["takes"][0]
    assert rejected["status"] == "rejected" and rejected["comment"] == "кот без хвоста"
    second = _step(state, "make")["takes"][1]
    assert second["note"] == "кот без хвоста" and second["params"]["seed"] == 7

    state = _settled(companion, run_id, "make", 2)
    with pytest.raises(ValueError, match="не ждёт оценки"):
        pipelines.verdict(companion, run_id, "make", 1, "approved")
    state = pipelines.verdict(companion, run_id, "make", 2, "approved", "годится")
    kept = _step(state, "make")["takes"][1]["kept"]["video"]
    asset, _, sha = kept.partition("@")
    assert asset.startswith("pl-") and jobs.asset_state(companion, asset)["sha"] == sha

    state = _settled(companion, run_id, "post", 1)
    post = _step(state, "post")["takes"][0]
    assert post["parent"] == {"step": "make", "n": 2} and post["by"] == "owner"
    out = companion / "jobs" / post["job"] / post["outputs"]["motion"]["file"]
    assert out.read_text(encoding="utf-8") == "post:B|кот|7|['image']"
    state = pipelines.verdict(companion, run_id, "post", 1, "approved")
    assert state["status"] == "done" and state["approved"] == 1

    events = [e for e in changes.read_events(companion) if e["kind"].startswith("pipeline_")]
    assert [e["kind"] for e in events] == ["pipeline_started", "pipeline_verdict", "pipeline_verdict",
                                           "pipeline_verdict"]
    assert "кот без хвоста" in events[1]["text"] and events[1]["by"] == "owner"
    assert pipelines.list_runs(companion)[0]["status"] == "done"


def test_a_step_without_a_gate_passes_its_takes_on(pack, companion):
    ungated = {**PIPELINE, "id": "tp-auto", "inputs": {},
               "steps": [{**PIPELINE["steps"][0], "inputs": {}, "gate": False}, PIPELINE["steps"][1]]}
    _write(pack / "pipelines" / "tp-auto.json", ungated)
    pipelines.register_pack(pack)
    run_id = pipelines.start_run(companion, "owner", "tp-auto", {}, {"prompt": "пёс"})["id"]
    state = _settled(companion, run_id, "post", 1)
    assert _step(state, "make")["takes"][0]["verdict_by"] == "pipeline"
    assert _step(state, "post")["takes"][0]["status"] == "review"


def test_a_run_refuses_bad_fields_and_inputs(pack, companion):
    pipelines.register_pack(pack)
    with pytest.raises(ValueError, match="prompt"):
        pipelines.start_run(companion, "owner", "tp-flow", {}, {})
    with pytest.raises(ValueError, match="нет входов"):
        pipelines.start_run(companion, "owner", "tp-flow", {"other": "x@" + "0" * 64}, {"prompt": "a"})
    with pytest.raises(ValueError, match="Нет конвейера"):
        pipelines.start_run(companion, "owner", "tp-none", {}, {"prompt": "a"})
    with pytest.raises(ValueError):
        pipelines.run_state(companion, "../../x")


def test_a_missing_operation_is_a_problem_of_the_pipeline(pack):
    pipelines.register_pack(pack)
    jobs.OPERATIONS.pop("tp-post")
    described = next(p for p in pipelines.listing() if p["id"] == "tp-flow")
    assert "tp-post" in described["problem"]


def test_a_stopped_run_starts_nothing_new(pack, companion):
    pipelines.register_pack(pack)
    run_id = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "кот"})["id"]
    _settled(companion, run_id, "make", 1)
    state = pipelines.stop(companion, "owner", run_id)
    assert state["stopped"] and state["status"] == "stopped"
    with pytest.raises(ValueError, match="остановлен"):
        pipelines.verdict(companion, run_id, "make", 1, "approved")
    with pytest.raises(ValueError, match="остановлен"):
        pipelines.again(companion, "owner", run_id, "make")


# ---- the entrances: the Studio (HTTP), agents (MCP), the owner's command line ----------------------------

def _studio(tmp_path):
    from buildbible.server.app import create_app
    from conftest import owner_client

    product = tmp_path / "product2"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Клип.**\n", encoding="utf-8")
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp2")}).json()
    return app, owner, f"/api/connected/{made['project_id']}", tmp_path / "comp2"


def _until(owner, url, step_id, count):
    def check():
        state = owner.get(url).json()
        takes = _step(state, step_id)["takes"]
        return state if len(takes) >= count and takes[count - 1]["status"] not in pipelines.LIVE else None
    return _wait(check, what=f"{step_id} take {count}")


def test_the_owner_runs_a_pipeline_and_gives_verdicts_in_the_studio(pack, tmp_path):
    from fastapi.testclient import TestClient

    pipelines.register_pack(pack)
    app, owner, base, _ = _studio(tmp_path)
    listed = owner.get(f"{base}/pipelines").json()
    assert "tp-flow" in [p["id"] for p in listed["pipelines"]] and listed["runs"] == []
    assert owner.post(f"{base}/pipelines/tp-flow/runs", json={"params": {}}).status_code == 422
    run = owner.post(f"{base}/pipelines/tp-flow/runs", json={"params": {"prompt": "кот"}})
    assert run.status_code == 202
    url = f"{base}/pipeline-runs/{run.json()['id']}"
    _until(owner, url, "make", 1)
    anon = TestClient(app)
    assert anon.post(f"{url}/takes/make/1/verdict", json={"verdict": "approved"}).status_code == 401
    assert owner.post(f"{url}/takes/make/1/verdict", json={"verdict": "maybe"}).status_code == 422
    answer = owner.post(f"{url}/takes/make/1/verdict", json={"verdict": "rejected", "comment": "мутно",
                                                             "again": True, "edits": {"seed": 3}})
    assert answer.status_code == 200 and _step(answer.json(), "make")["takes"][1]["params"]["seed"] == 3
    _until(owner, url, "make", 2)
    owner.post(f"{url}/takes/make/2/verdict", json={"verdict": "approved"})
    state = _until(owner, url, "post", 1)
    assert _step(state, "post")["takes"][0]["status"] == "review"
    more = owner.post(f"{url}/steps/post/again", json={"parent": 2, "comment": "ещё раз"})
    assert more.status_code == 202 and len(_step(more.json(), "post")["takes"]) == 2
    assert owner.post(f"{url}/steps/post/again", json={"parent": 1}).status_code == 422, "take 1 was rejected"
    assert owner.post(f"{url}/stop").json()["stopped"]
    assert owner.get(f"{base}/pipeline-runs/p-nothing").status_code == 404


def test_an_agent_starts_and_reads_runs_but_has_no_verdict(pack, companion):
    import asyncio

    from buildbible.onboarding.mcp_server import build_server

    pipelines.register_pack(pack)
    server = build_server(companion, "tester")
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"list_pipelines", "start_pipeline", "pipeline_status", "pipeline_again"} <= names
    assert not any("verdict" in n or "approve" in n for n in names)

    def call(name, arguments):
        result = asyncio.run(server.call_tool(name, arguments))
        content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
        return "".join(getattr(c, "text", str(c)) for c in content)

    assert "tp-flow" in call("list_pipelines", {})
    text = call("start_pipeline", {"pipeline": "tp-flow", "params": {"prompt": "кот"}})
    run_id = text.split()[0]
    assert pipelines.run_state(companion, run_id)["by"] == "agent:tester"
    _settled(companion, run_id, "make", 1)
    pipelines.verdict(companion, run_id, "make", 1, "rejected", "хвост пропал")
    status = call("pipeline_status", {"run": run_id})
    assert "комментарий владельца: хвост пропал" in status and "clip.txt" in status
    again = call("pipeline_again", {"run": run_id, "step": "make", "edits": {"prompt": "кот с хвостом"},
                                    "note": "добавил хвост"})
    assert "дубль 2" in again
    take = _step(pipelines.run_state(companion, run_id), "make")["takes"][1]
    assert take["by"] == "agent:tester" and take["note"] == "добавил хвост"


def test_the_owner_can_do_the_same_from_the_command_line(pack, companion, monkeypatch, capsys):
    from buildbible import cli
    from buildbible.onboarding import machine_lock

    pipelines.register_pack(pack)
    monkeypatch.setattr(machine_lock, "state_dir", lambda: companion.parent / "state")
    monkeypatch.setattr(jobs, "load_operations", lambda state=None, **kw: jobs.OPERATIONS)
    assert cli.main(["pipeline", str(companion), "start", "tp-flow", "--set", "prompt=кот"]) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["status"] == "review"  # the command waited for the gate
    assert cli.main(["pipeline", str(companion), "verdict", run["id"], "--step", "make", "--take", "1",
                     "--reject", "--comment", "нет", "--again", "--edit", "seed=5"]) == 0
    state = json.loads(capsys.readouterr().out)
    assert _step(state, "make")["takes"][1]["params"]["seed"] == 5 and state["status"] == "review"


# ---- found in review: a name taken in advance, a dead process, a step that cannot start --------------------

def test_an_asset_named_in_advance_never_stands_in_for_the_approved_take(pack, companion):
    pipelines.register_pack(pack)
    run_id = pipelines.start_run(companion, "agent:tester", "tp-flow", {}, {"prompt": "кот"})["id"]
    _settled(companion, run_id, "make", 1)
    (companion.parent / "product" / "art" / "fake.txt").write_text("подмена", encoding="utf-8")
    guess = f"pl-{run_id[2:14]}-make-1-video"
    jobs.import_asset(companion, "agent:tester", guess, "product", "art/fake.txt")
    state = pipelines.verdict(companion, run_id, "make", 1, "approved")
    kept = _step(state, "make")["takes"][0]["kept"]["video"]
    assert kept.split("@")[0] == guess + "-2"
    post = _step(_settled(companion, run_id, "post", 1), "post")["takes"][0]
    out = companion / "jobs" / post["job"] / post["outputs"]["motion"]["file"]
    assert out.read_text(encoding="utf-8").startswith("post:A|кот|1")


def test_a_take_whose_process_is_gone_fails_instead_of_running_forever(pack, companion):
    import threading

    gate = threading.Event()

    def slow(engine, settings, inputs, params, out):
        gate.wait(10)
        return _fake_run(engine, settings, inputs, params, out)
    engines.register_executor(engines.Executor("tp-fake", slow, lambda engine, settings: None))
    pipelines.register_pack(pack)
    run_id = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "кот"})["id"]
    job = _step(pipelines.run_state(companion, run_id), "make")["takes"][0]["job"]
    try:
        with jobs._ACTIVE_GUARD:  # as if another process ran it and closed
            ctx = jobs.ACTIVE.pop(jobs._key(companion, job))
        (companion / "jobs" / job / "worker.json").write_text(json.dumps({"pid": 2 ** 22 + 7}), encoding="utf-8")
        take = _step(pipelines.run_state(companion, run_id), "make")["takes"][0]
        assert take["status"] == "failed" and "закрылся" in take["error"]
    finally:
        gate.set()
        ctx.done.wait(10)


def test_a_next_step_that_cannot_start_is_said_on_the_take_and_the_run_stays_readable(pack, companion, monkeypatch):
    pipelines.register_pack(pack)
    run_id = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "кот"})["id"]
    _settled(companion, run_id, "make", 1)
    monkeypatch.setattr(pipelines, "TAKES_PER_STEP", 0)
    state = pipelines.verdict(companion, run_id, "make", 1, "approved")
    take = _step(state, "make")["takes"][0]
    assert take["status"] == "approved" and "следующий шаг не начат" in take["error"]
    assert pipelines.run_state(companion, run_id)["id"] == run_id


class Tag(BaseModel):
    model_config = {"extra": "forbid"}
    tag: str = "x"
    seed: int = 1


def _tag(inputs, params, out):
    target = out / "tag.txt"
    target.write_text(f"{params.tag}|{params.seed}|{sorted(inputs)}", encoding="utf-8")
    return {"result": target}


@pytest.fixture
def tagger():
    jobs.register(jobs.Operation("tp-tag", "Пометить", [], Tag, _tag, ["result"], derives=True,
                                 labels={"result": "пометка"}, optional=["image"]))
    yield "tp-tag"
    jobs.OPERATIONS.pop("tp-tag", None)


def test_any_operation_can_wait_for_the_owner_at_a_gate(tagger, companion):
    """V-89: a workshop puts acceptance on any stage without a pipeline file of its own."""
    frame = jobs.import_asset(companion, "owner", "frame", "product", "art/frame.png")["sha"]
    with pytest.raises(ValueError, match="Нет операции"):
        pipelines.start_gated(companion, "owner", "tp-nothing", {}, {})
    with pytest.raises(ValueError, match="Поле seed"):
        pipelines.start_gated(companion, "owner", tagger, {}, {"seed": "много"})
    with pytest.raises(ValueError, match="нет полей bogus"):
        pipelines.start_gated(companion, "owner", tagger, {}, {}, edit=["bogus"])
    run = pipelines.start_gated(companion, "owner", tagger, {"image": f"frame@{frame}"}, {"tag": "кот"},
                                title="Риг героя", edit=["seed"])
    assert run["title"] == "Риг героя" and run["pipeline"] == tagger
    state = _settled(companion, run["id"], pipelines.GATED_STEP, 1)
    take = _step(state, pipelines.GATED_STEP)["takes"][0]
    assert take["status"] == "review" and take["params"] == {"tag": "кот", "seed": 1}
    assert list(_step(state, pipelines.GATED_STEP)["edit"]) == ["seed"]
    with pytest.raises(ValueError, match="не правится"):
        pipelines.verdict(companion, run["id"], pipelines.GATED_STEP, 1, "rejected", "не то", again=True,
                          edits={"tag": "пёс"})
    state = pipelines.verdict(companion, run["id"], pipelines.GATED_STEP, 1, "rejected", "другой seed",
                              again=True, edits={"seed": 5})
    state = _settled(companion, run["id"], pipelines.GATED_STEP, 2)
    second = _step(state, pipelines.GATED_STEP)["takes"][1]
    out = companion / "jobs" / second["job"] / second["outputs"]["result"]["file"]
    assert out.read_text(encoding="utf-8") == "кот|5|['image']"
    state = pipelines.verdict(companion, run["id"], pipelines.GATED_STEP, 2, "approved")
    assert state["status"] == "done" and second["n"] == 2
    kept = _step(state, pipelines.GATED_STEP)["takes"][1]["kept"]["result"]
    assert jobs.asset_state(companion, kept.partition("@")[0])["sha"] == kept.partition("@")[2]

    # the owner's text is his own: «{{x}}» in it is not a field of a run and reaches the job as typed
    run = pipelines.start_gated(companion, "owner", tagger, {}, {"tag": "{{x}}"})
    state = _settled(companion, run["id"], pipelines.GATED_STEP, 1)
    take = _step(state, pipelines.GATED_STEP)["takes"][0]
    assert take["params"]["tag"] == "{{x}}"
    assert (companion / "jobs" / take["job"] / take["outputs"]["result"]["file"]).read_text(encoding="utf-8").startswith("{{x}}|")


def test_the_owner_and_an_agent_start_a_gated_operation(tagger, tmp_path, monkeypatch):
    import asyncio

    from buildbible.onboarding.mcp_server import build_server

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    app, owner, base, companion = _studio(tmp_path)
    assert owner.post(f"{base}/gated-runs", json={"operation": "tp-nothing"}).status_code == 422
    run = owner.post(f"{base}/gated-runs", json={"operation": tagger, "params": {"seed": 2}, "edit": ["seed"]})
    assert run.status_code == 202 and run.json()["by"] == "owner"
    server = build_server(companion, "tester")
    result = asyncio.run(server.call_tool("start_gated_job", {"operation": tagger, "params": {}}))
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    run_id = "".join(getattr(c, "text", str(c)) for c in content).split()[0]
    assert pipelines.run_state(companion, run_id)["by"] == "agent:tester"

def test_owner_review_draft_round_and_verdict_share_the_take(pack, companion):
    pipelines.register_pack(pack)
    run = pipelines.start_run(companion, "agent:test", "tp-flow", {}, {"prompt": "take"})["id"]
    take = _step(_settled(companion, run, "make", 1), "make")["takes"][0]
    target = {"job": take["job"], "output": "video", "sha": take["outputs"]["video"]["sha"]}

    def review(action, rev, text=None, by="owner", **kwargs):
        return pipelines.review_take(companion, by, run, "make", 1, action, rev,
                                     kwargs.get("target", target), text=text)
    with pytest.raises(PermissionError):
        review("draft", 0, "agent cannot act as owner", by="agent:test")
    with pytest.raises(jobs.Conflict):
        review("draft", 0, "wrong target", target={**target, "sha": "0"*64})
    first = _step(review("draft", 0, "foot slides"), "make")["takes"][0]["review"]
    assert first["revision"] == 1 and first["draft"]["text"] == "foot slides" and not first["rounds"]
    with pytest.raises(jobs.Conflict):
        review("draft", 0, "stale overwrite")
    with pytest.raises(jobs.Conflict):
        pipelines.verdict(companion, run, "make", 1, "approved")
    sealed = _step(review("submit", 1), "make")["takes"][0]["review"]
    assert sealed["revision"] == 2 and sealed["draft"] is None
    review("draft", 2, "second observation")
    with pytest.raises(jobs.Conflict):
        pipelines.verdict(companion, run, "make", 1, "approved", review_revision=3, review_target=target)
    review("submit", 3)
    with pytest.raises(jobs.Conflict):
        pipelines.verdict(companion, run, "make", 1, "approved", review_revision=2, review_target=target)
    done = pipelines.verdict(companion, run, "make", 1, "approved", review_revision=4, review_target=target)
    made = _step(done, "make")["takes"][0]
    assert made["job"] == target["job"] and made["outputs"]["video"]["sha"] == target["sha"]
    assert made["review"]["verdict_round"] == 2 and made["review"]["revision"] == 5
    assert [r["text"] for r in made["review"]["rounds"]] == ["foot slides", "second observation"]
    assert _step(done, "post")["takes"][0]["parent"] == {"step": "make", "n": 1}


def test_review_reject_and_retake_preserve_lineage_and_require_cas(pack, companion):
    pipelines.register_pack(pack)
    run = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "take"})["id"]
    old = _step(_settled(companion, run, "make", 1), "make")["takes"][0]
    target = {"job": old["job"], "output": "video", "sha": old["outputs"]["video"]["sha"]}
    pipelines.review_take(companion, "owner", run, "make", 1, "draft", 0, target, text="new angle")
    pipelines.review_take(companion, "owner", run, "make", 1, "submit", 1, target)
    with pytest.raises(jobs.Conflict):
        pipelines.again(companion, "owner", run, "make")
    with pytest.raises(ValueError):
        pipelines.verdict(companion, run, "make", 1, "rejected", again=True, edits={"bad": True},
                          review_revision=2, review_target=target)
    still_pending = _step(pipelines.run_state(companion, run), "make")["takes"][0]
    assert still_pending["status"] == "review" and still_pending["review"]["revision"] == 2
    new = pipelines.verdict(companion, run, "make", 1, "rejected", again=True, edits={"prompt": "new shot"},
                            review_revision=2, review_target=target)
    first, second = _step(new, "make")["takes"]
    assert first["status"] == "rejected" and first["review"]["verdict_round"] == 1
    assert second["attempt_of"] == {"step": "make", "n": 1} and second["parent"] is None
    assert second["job"] != first["job"] and second["review_required"]
    assert not _step(new, "post")["takes"]


def test_after_an_approved_reviewed_take_a_plain_variant_is_allowed(pack, companion):
    pipelines.register_pack(pack)
    run = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "take"})["id"]
    take = _step(_settled(companion, run, "make", 1), "make")["takes"][0]
    target = {"job": take["job"], "output": "video", "sha": take["outputs"]["video"]["sha"]}
    pipelines.review_take(companion, "owner", run, "make", 1, "draft", 0, target, text="fine")
    pipelines.review_take(companion, "owner", run, "make", 1, "submit", 1, target)
    pipelines.verdict(companion, run, "make", 1, "approved", review_revision=2, review_target=target)
    more = _step(pipelines.again(companion, "owner", run, "make"), "make")["takes"]
    assert [t["n"] for t in more] == [1, 2] and more[0]["status"] == "approved"
    assert "attempt_of" not in more[1] or more[1]["attempt_of"] is None


def test_bound_take_stale_verdict_and_explicit_retake_are_single_write(pack, companion):
    pipelines.register_pack(pack)
    run = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "take"})["id"]
    old = _step(_settled(companion, run, "make", 1), "make")["takes"][0]
    target = {"job": old["job"], "output": "video", "sha": old["outputs"]["video"]["sha"]}
    pipelines.review_take(companion, "owner", run, "make", 1, "draft", 0, target, text="")
    pipelines.review_take(companion, "owner", run, "make", 1, "submit", 1, target)
    pipelines.verdict(companion, run, "make", 1, "rejected", review_revision=2, review_target=target)
    with pytest.raises(jobs.Conflict):
        pipelines.verdict(companion, run, "make", 1, "approved", review_revision=2, review_target=target)
    with pytest.raises(PermissionError):
        pipelines.again(companion, "agent:tester", run, "make", source_take=1,
                        review_revision=3, review_target=target)
    made = pipelines.again(companion, "owner", run, "make", source_take=1,
                           review_revision=3, review_target=target)
    assert _step(made, "make")["takes"][-1]["attempt_of"] == {"step": "make", "n": 1}
    with pytest.raises(jobs.Conflict):
        pipelines.again(companion, "owner", run, "make", source_take=1,
                        review_revision=3, review_target=target)
    retake = _step(_settled(companion, run, "make", 2), "make")["takes"][-1]
    assert retake["job"] != old["job"] and retake["review_required"]
    with pytest.raises(jobs.Conflict):
        pipelines.verdict(companion, run, "make", 2, "approved")


def test_review_targets_content_not_only_workbench_output_alias(pack, companion):
    pipelines.register_pack(pack)
    run = pipelines.start_run(companion, "owner", "tp-flow", {}, {"prompt": "take"})["id"]
    take = _step(_settled(companion, run, "make", 1), "make")["takes"][0]
    output = take["outputs"]["video"]
    target = {"job": take["job"], "output": "video", "sha": output["sha"]}
    saved = companion / "jobs" / take["job"] / output["file"]
    saved.write_bytes(b"tampered test data")
    with pytest.raises(jobs.Conflict, match="no longer matches"):
        pipelines.review_take(companion, "owner", run, "make", 1, "draft", 0, target, text="stale")
    assert "review" not in _step(pipelines.run_state(companion, run), "make")["takes"][0]
