"""BB-50.2: the workbench over HTTP — the Studio panel's side of the job contract.

The routes are a thin wrapper of ``onboarding/jobs.py``: the owner adds an asset, starts an operation,
looks at the preview, applies it or takes it back. The operation here is a neutral test one.
"""
import base64
import hashlib

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from buildbible.onboarding import jobs
from buildbible.server.app import create_app
from conftest import owner_client


class Shift(BaseModel):
    by: int = Field(ge=1, le=255)


def _shift(inputs, params, out):
    data = inputs["source"].read_bytes()
    target = out / inputs["source"].name
    target.write_bytes(bytes((b + params.by) % 256 for b in data))
    return {"result": target}


@pytest.fixture(autouse=True)
def operation(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    jobs.register(jobs.Operation("http-shift", "Сдвиг байтов", ["source"], Shift, _shift, ["result"]))
    yield
    jobs.OPERATIONS.pop("http-shift", None)


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def studio(tmp_path):
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Поправить текстуру.**\n", encoding="utf-8")
    (product / "art" / "skin.bin").write_bytes(b"\x01\x02\x03")
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    return app, owner, product, f"/api/connected/{made['project_id']}"


def _wait(owner, url):
    for _ in range(400):
        state = owner.get(url).json()
        if state["finished"]:
            return state
    raise AssertionError("the job did not finish")


def test_the_owner_goes_from_a_file_to_an_applied_preview_and_back(studio):
    app, owner, product, base = studio
    before = _snapshot(product)
    empty = owner.get(f"{base}/workbench").json()
    assert empty["assets"] == [] and empty["jobs"] == [] and isinstance(empty["load_errors"], dict)
    shift = next(o for o in empty["operations"] if o["id"] == "http-shift")
    assert shift["inputs"] == ["source"] and shift["params"]["properties"]["by"]["maximum"] == 255

    added = owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin", "task": "T1"})
    assert added.status_code == 201
    asset = added.json()
    assert asset == jobs.asset_state(product.parent / "comp", "skin"), "the route answers what the contract says"
    original, generation = asset["sha"], asset["generation"]
    assert owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin"}).status_code == 409, \
        "an asset of that name is already there"

    started = owner.post(f"{base}/jobs", json={"operation": "http-shift", "inputs": {"source": f"skin@{original}"},
                                               "params": {"by": 1}, "key": "one"})
    assert started.status_code == 202
    job = _wait(owner, f"{base}/jobs/{started.json()['id']}")
    assert job["status"] == "preview" and job["by"] == "owner"
    shown = owner.get(f"{base}/workbench").json()
    assert [a["sha"] for a in shown["assets"]] == [original], "a preview does not change the asset"
    assert shown["jobs"][0]["id"] == job["id"] and shown["jobs"][0]["outputs"]["result"]["sha"]

    output = owner.get(f"{base}/file", params={"root": "companion", "path": f"jobs/{job['id']}/{job['outputs']['result']['file']}"})
    assert output.status_code == 200 and output.content == b"\x02\x03\x04"
    assert output.headers["x-content-type-options"] == "nosniff"

    applied = owner.post(f"{base}/assets/skin/apply", json={"job": job["id"], "output": "result", "expected": original,
                                                             "generation": generation})
    assert applied.status_code == 200 and applied.json()["can_undo"] and applied.json()["sha"] != original
    current = applied.json()
    revision = owner.get(f"{base}/file", params={"root": "companion", "path": current["file"]})
    assert revision.content == b"\x02\x03\x04"

    undone = owner.post(f"{base}/assets/skin/undo", json={"expected": current["sha"], "generation": current["generation"]})
    assert undone.status_code == 200 and undone.json()["sha"] == original and not undone.json()["can_undo"]
    assert [e["action"] for e in undone.json()["log"]] == ["import", "apply", "undo"]
    assert _snapshot(product) == before, "nothing is written into the product"


def test_a_stale_apply_or_undo_is_a_conflict_and_changes_nothing(studio):
    app, owner, product, base = studio
    asset = owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin"}).json()
    original = asset["sha"]
    ids = []
    for by in (1, 2):
        started = owner.post(f"{base}/jobs", json={"operation": "http-shift", "inputs": {"source": f"skin@{original}"},
                                                   "params": {"by": by}}).json()
        ids.append(_wait(owner, f"{base}/jobs/{started['id']}")["id"])
    first = owner.post(f"{base}/assets/skin/apply", json={"job": ids[0], "output": "result", "expected": original,
                                                           "generation": asset["generation"]}).json()
    late = owner.post(f"{base}/assets/skin/apply", json={"job": ids[1], "output": "result", "expected": original,
                                                          "generation": asset["generation"]})
    assert late.status_code == 409
    assert owner.get(f"{base}/workbench").json()["assets"][0]["sha"] == first["sha"], "the asset stays as it was"
    # the same content after an undo, but history the caller has not seen: the generation tells
    owner.post(f"{base}/assets/skin/undo", json={"expected": first["sha"], "generation": first["generation"]})
    again = owner.post(f"{base}/assets/skin/apply", json={"job": ids[1], "output": "result", "expected": original,
                                                           "generation": asset["generation"]})
    assert again.status_code == 409
    assert owner.post(f"{base}/assets/skin/undo", json={"expected": original, "generation": 3}).status_code == 409, \
        "nothing left to undo"


def test_the_panel_tells_that_the_file_of_the_project_is_newer_and_takes_it_under_the_same_name(studio):
    app, owner, product, base = studio
    first = owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin"}).json()
    told = lambda: owner.get(f"{base}/workbench").json()["assets"]  # noqa: E731
    assert "behind" not in told()[0]
    same = owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin"})
    assert same.status_code == 409 and "не менялся" in same.json()["detail"]
    (product / "art" / "skin.bin").write_bytes(b"\x05\x06\x07\x08")
    assert told()[0]["behind"] == {"source": "product", "path": "art/skin.bin"}
    renewed = owner.post(f"{base}/assets", json={"asset": "skin", **told()[0]["behind"]})
    assert renewed.status_code == 201 and renewed.json()["can_undo"] and renewed.json()["sha"] != first["sha"]
    assert [a["asset"] for a in told()] == ["skin"] and "behind" not in told()[0]


def test_a_file_from_the_owners_computer_becomes_an_asset_and_its_next_revision(studio):
    app, owner, product, base = studio
    text = base64.b64encode(b"first").decode()
    made = owner.post(f"{base}/assets/upload", json={"asset": "mask", "name": "mask.bin", "data_base64": text})
    assert made.status_code == 201 and made.json()["asset"] == "mask" and made.json()["file"].endswith("/mask.bin")
    state = made.json()
    nxt = owner.post(f"{base}/assets/upload", json={"asset": "mask", "name": "mask.bin", "expected": state["sha"],
                                                     "generation": state["generation"],
                                                     "data_base64": base64.b64encode(b"second").decode()})
    assert nxt.status_code == 201 and nxt.json()["can_undo"] and nxt.json()["sha"] != state["sha"]
    stale = owner.post(f"{base}/assets/upload", json={"asset": "mask", "name": "mask.bin", "expected": state["sha"],
                                                       "generation": state["generation"],
                                                       "data_base64": base64.b64encode(b"third").decode()})
    assert stale.status_code == 409
    for body in ({"asset": "m2", "name": "m.bin", "data_base64": "not base64!"},
                 {"asset": "m2", "name": "m.bin", "data_base64": text, "expected": state["sha"]},
                 {"asset": "m2", "name": "m.bin", "data_base64": text, "generation": 1},
                 {"asset": "m2", "name": "m.bin", "data_base64": text, "command": "x"},
                 {"asset": "../m2", "name": "m.bin", "data_base64": text}):
        assert owner.post(f"{base}/assets/upload", json=body).status_code == 422, body
    assert [a["asset"] for a in owner.get(f"{base}/workbench").json()["assets"]] == ["mask"]


def test_the_workbench_is_the_owners_and_takes_no_paths_out_of_the_project(studio):
    app, owner, product, base = studio
    anon = TestClient(app)
    asset = owner.post(f"{base}/assets", json={"asset": "skin", "path": "art/skin.bin"}).json()
    sha = asset["sha"]
    for method, path, body in (
            ("get", "/workbench", None),
            ("post", "/assets", {"asset": "a", "path": "art/skin.bin"}),
            ("post", "/assets/upload", {"asset": "a", "name": "a.bin", "data_base64": "YQ=="}),
            ("post", "/assets/skin/apply", {"job": "j-" + "0" * 24, "output": "result", "expected": sha, "generation": 1}),
            ("post", "/assets/skin/undo", {"expected": sha, "generation": 1})):
        answer = anon.get(base + path) if method == "get" else anon.post(base + path, json=body)
        assert answer.status_code == 401, path
    for path in ("../comp/events/events.jsonl", "/etc/passwd", "art/../../comp/.buildbible/project.json", "art/missing.bin", "art"):
        refused = owner.post(f"{base}/assets", json={"asset": "other", "path": path})
        assert refused.status_code in (404, 422), path
    assert owner.post(f"{base}/assets", json={"asset": "other", "path": "art/skin.bin", "source": "nowhere"}).status_code in (404, 422)
    assert owner.post(f"{base}/assets", json={"asset": "other", "path": "art/skin.bin", "extra": 1}).status_code == 422
    assert owner.post(f"{base}/assets/skin/apply", json={"job": "j-" + "0" * 24, "output": "result", "expected": sha,
                                                          "generation": 1}).status_code == 404, "no such job"
    assert owner.post(f"{base}/assets/skin/apply", json={"job": "j-" + "0" * 24, "output": "result",
                                                          "expected": sha}).status_code == 422, "generation is required"
    assert owner.post(f"{base}/assets/ghost/undo", json={"expected": sha, "generation": 1}).status_code in (404, 409, 422)
    assert [a["asset"] for a in owner.get(f"{base}/workbench").json()["assets"]] == ["skin"]
    assert owner.get("/api/connected/nope/workbench").status_code == 404


def test_owner_review_round_is_bound_to_the_actual_take_and_does_not_run_a_job(studio):
    from time import monotonic, sleep

    app, owner, _, base = studio
    asset = owner.post(base + "/assets", json={"asset": "round-source", "path": "art/skin.bin"}).json()
    response = owner.post(base + "/gated-runs", json={
        "operation": "http-shift", "inputs": {"source": f"round-source@{asset['sha']}"}, "params": {"by": 1},
    })
    assert response.status_code == 202, response.text
    run_url = base + "/pipeline-runs/" + response.json()["id"]
    deadline = monotonic() + 10
    while monotonic() < deadline:
        run = owner.get(run_url).json()
        step = run["steps"][0]
        take = step["takes"][0]
        if take["status"] == "review":
            break
        sleep(0.03)
    assert take["status"] == "review"
    endpoint = f"{run_url}/takes/{step['id']}/1"
    pin = {"job": take["job"], "output": "result", "sha": take["outputs"]["result"]["sha"]}
    payload = {"action": "draft", "expected_revision": 0, "target": pin, "text": "Hold this frame"}
    assert TestClient(app).post(endpoint + "/review", json=payload).status_code in (401, 403)
    assert owner.post(endpoint + "/review", json={**payload, "expected_revision": True}).status_code == 422
    assert owner.post(endpoint + "/review", json={**payload, "target": {**pin, "sha": "0"*64}}).status_code == 409
    draft = owner.post(endpoint + "/review", json=payload)
    assert draft.status_code == 200, draft.text
    assert owner.post(endpoint + "/review", json=payload).status_code == 409
    submit = owner.post(endpoint + "/review", json={"action": "submit", "expected_revision": 1, "target": pin})
    assert submit.status_code == 200, submit.text
    takes = submit.json()["steps"][0]["takes"]
    assert len(takes) == 1
    assert takes[0]["job"] == pin["job"] and takes[0]["status"] == "review"
    assert takes[0]["review"]["rounds"][0]["text"] == "Hold this frame"
    assert owner.post(endpoint + "/verdict", json={
        "verdict": "approved", "review_revision": 1, "review_target": pin,
    }).status_code == 409
    decided = owner.post(endpoint + "/verdict", json={
        "verdict": "approved", "review_revision": 2, "review_target": pin,
    })
    assert decided.status_code == 200, decided.text
    assert decided.json()["steps"][0]["takes"][0]["review"]["verdict_round"] == 1


def test_the_panel_is_a_script_of_the_studio_that_shows_data_as_text_only():
    """BB-50.4, the static part: the behaviour is checked in a browser."""
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"
    panel = (web / "workbench.js").read_text(encoding="utf-8")
    assert "innerHTML" not in panel and "eval(" not in panel and "new Function" not in panel
    assert "window.BBWorkbench = { panel, open: load, capabilities, inputFor, fill, upload }" in panel
    assert '<script src="/static/workbench.js"></script>' in (web / "index.html").read_text(encoding="utf-8")
    page = (web / "connected.js").read_text(encoding="utf-8")
    assert "window.BBWorkbench.panel(" in page and "window.BBWorkbench.open(current)" in page
    # a file from the computer goes whole to /assets/<asset>/content (tests/test_workbench_media.py)
    for route in ("/workbench", "/content?name=", "/apply", "/undo", "/jobs"):
        assert route in panel, f"the panel calls {route}"
