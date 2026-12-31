"""A workbench that a project ships in its own package: its tool in the menu «Инструменты» and its operations
only in that project (WB-PLUG-1, WB-PLUG-4); an output kept as an asset becomes the input of the next job."""
import pytest
from pydantic import BaseModel

from buildbible.onboarding import jobs
from buildbible.server.app import create_app
from conftest import owner_client


class NoParams(BaseModel):
    pass


def _copy(inputs, params, out):
    source = inputs["source"]
    target = out / (source.stem + ".made.txt")
    target.write_bytes(source.read_bytes() + b"+")
    return {"made": target}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    app = create_app(tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    bases = {}
    for name in ("own", "other"):
        product = tmp_path / name
        product.mkdir()
        (product / "take.txt").write_text("x", encoding="utf-8")
        made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / f"{name}-comp")}).json()
        bases[name] = (made["project_id"], f"/api/connected/{made['project_id']}", product)
    own = bases["own"][2]
    jobs.register(jobs.Operation("pkg-make", "Сделать", ["source"], NoParams, _copy, ["made"], derives=True, product=own))
    jobs.register(jobs.Operation("pkg-again", "Ещё раз", ["source"], NoParams, _copy, ["made"], derives=True, product=own))
    jobs.register_tool(jobs.Tool("pkg-tool", "Пакетный инструмент", "Делает файлы.", ["pkg-make", "pkg-again", "pkg-gone"],
                                 product=own))
    yield owner, bases
    for name in ("pkg-make", "pkg-again"):
        jobs.OPERATIONS.pop(name, None)
    jobs.TOOLS.pop("pkg-tool", None)


def _wait(owner, url):
    for _ in range(400):
        state = owner.get(url).json()
        if state["finished"]:
            return state
    raise AssertionError("the job did not finish")


def test_the_tool_is_in_the_menu_for_its_project_only(studio):
    owner, bases = studio
    tools = [t for t in owner.get("/api/workbench/tools").json()["tools"] if t["id"] == "pkg-tool"]
    assert len(tools) == 1
    tool = tools[0]
    assert tool["project"] == bases["own"][0] and tool["title"] == "Пакетный инструмент"
    assert tool["operations"] == ["pkg-make", "pkg-again"], "an operation that is not loaded is left out"

    own = owner.get(f"{bases['own'][1]}/workbench").json()
    other = owner.get(f"{bases['other'][1]}/workbench").json()
    assert {"pkg-make", "pkg-again"} <= {o["id"] for o in own["operations"]}
    assert "pkg-tool" in {t["id"] for t in own["tools"]}
    assert not {"pkg-make", "pkg-again"} & {o["id"] for o in other["operations"]}
    assert "pkg-tool" not in {t["id"] for t in other["tools"]}
    assert all(t["product"] is None for t in other["tools"])


def test_another_project_cannot_start_it_and_a_kept_output_feeds_the_next_job(studio):
    owner, bases = studio
    _pid, other, _ = bases["other"]
    source = owner.post(f"{other}/assets", json={"asset": "take", "path": "take.txt"}).json()
    refused = owner.post(f"{other}/jobs", json={"operation": "pkg-make", "inputs": {"source": f"take@{source['sha']}"},
                                                "params": {}})
    assert refused.status_code == 422 and "другому проекту" in refused.json()["detail"]

    _pid, own, _ = bases["own"]
    source = owner.post(f"{own}/assets", json={"asset": "take", "path": "take.txt"}).json()
    started = owner.post(f"{own}/jobs", json={"operation": "pkg-make", "inputs": {"source": f"take@{source['sha']}"},
                                              "params": {}})
    assert started.status_code == 202
    done = _wait(owner, f"{own}/jobs/{started.json()['id']}")
    assert done["status"] == "preview"
    kept = owner.post(f"{own}/jobs/{done['id']}/keep", json={"output": "made", "asset": "take.made"})
    assert kept.status_code == 201
    again = owner.post(f"{own}/jobs", json={"operation": "pkg-again", "inputs": {"source": f"take.made@{kept.json()['sha']}"},
                                            "params": {}})
    assert _wait(owner, f"{own}/jobs/{again.json()['id']}")["status"] == "preview"


def test_operations_of_every_project_stay_everywhere(tmp_path):
    jobs.register(jobs.Operation("pkg-common", "Общая", ["source"], NoParams, _copy, ["made"]))
    try:
        listed = {o["id"] for o in jobs.describe_operations(tmp_path / "any", scoped=True)}
        assert "pkg-common" in listed
        assert jobs.belongs(jobs.OPERATIONS["pkg-common"], None)
    finally:
        jobs.OPERATIONS.pop("pkg-common", None)
    with pytest.raises(ValueError):
        jobs.register_tool(jobs.Tool("bad tool", "x", "", ["a"]))
    with pytest.raises(ValueError):
        jobs.register_tool(jobs.Tool("empty", "x", "", []))
