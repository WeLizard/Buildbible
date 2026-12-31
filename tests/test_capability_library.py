"""Owner administration, two-project scope and normal stdio access to a third capability."""
import asyncio
import json
import os
import shutil
import subprocess
import zipfile
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from buildbible.onboarding import capability_library as library, discovery, jobs, mcp_server
from buildbible.server.app import create_app
from conftest import owner_client
from test_discovery_pilot import world

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "discovery"


def example(name):
    return json.loads((EXAMPLES / name).read_bytes())


@pytest.fixture
def installed_text_stats_provider(tmp_path, monkeypatch):
    """Expose the generic example as an installed provider without host tools or a wheel builder."""
    source = EXAMPLES / "text-stats"
    site = tmp_path / "text-stats-site"
    site.mkdir()
    for module in ("bb_text_stats.py", "bb_text_stats_run.py"):
        shutil.copy2(source / module, site / module)
    (site / "bb_text_stats_workbench.py").write_text(
        "from buildbible.onboarding import jobs\n"
        "from bb_text_stats import operation\n"
        "def configure(_state_dir):\n"
        "    jobs.register(operation())\n",
        encoding="utf-8",
    )
    dist = site / "buildbible_text_stats_example-1.0.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: buildbible-text-stats-example\nVersion: 1.0.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        "[buildbible.workbench]\ntext-stats = bb_text_stats_workbench\n"
        "[buildbible.capability]\nlocal.text-stats.v1 = bb_text_stats:operation\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.setattr(jobs, "OPERATIONS", dict(jobs.OPERATIONS))
    discovery.invalidate_provider_cache()
    try:
        yield site, example("text-stats/operation.json")
    finally:
        discovery.invalidate_provider_cache()
        for module in ("bb_text_stats", "bb_text_stats_run", "bb_text_stats_workbench"):
            sys.modules.pop(module, None)


def test_legacy_job_with_unreadable_catalog(world, monkeypatch):
    from pydantic import BaseModel

    class Params(BaseModel):
        pass

    state, projects, _ = world
    companion = projects[0][1]
    (state / "workbench/discovery-catalog.json").write_bytes(b"invalid")
    monkeypatch.delenv("BUILDBIBLE_MCP_PROFILE")
    op = jobs.Operation("example-legacy", "Example", [], Params, lambda *_: {})
    monkeypatch.setitem(jobs.OPERATIONS, op.id, op)
    server = mcp_server.build_server(companion, "demo")
    asyncio.run(server.call_tool("start_job", {"operation": op.id, "inputs": {}}))
    history = jobs.list_jobs(companion, operation=op.id)
    assert len(history) == 1
    deadline = time.monotonic() + 10
    while not jobs.job_state(companion, history[0]["id"])["finished"] and time.monotonic() < deadline:
        time.sleep(.05)
    assert jobs.job_state(companion, history[0]["id"])["status"] == "preview"


def test_owner_scope_and_versions(world):
    state, projects, _ = world
    companion = projects[0][1]
    app = create_app(state / "bb.db")
    manifest = example("review-skill.json")
    cap = manifest["id"]
    with owner_client(app) as client:
        project = next(x["id"] for x in client.get("/api/connected").json()
                       if Path(x["companion"]).resolve() == companion.resolve())
        url = f"/api/connected/{project}/capabilities/{cap}"
        upload = "/api/capabilities/import"
        denied = TestClient(app)
        grant = {"version": 1, "expected": None, "enabled": True}
        assert denied.post(upload, json=manifest).status_code == 401
        assert denied.put(url, json=grant).status_code == 401
        denied.headers["X-BuildBible-Helper-Token"] = app.state.helper_token
        assert denied.put(url, json=grant).status_code == 403
        assert denied.post(upload, json=manifest).status_code == 403
        assert client.post(upload, json={**manifest, "command": "unspecified"}).status_code == 422
        assert client.post(upload, json=manifest).status_code == 200
        assert client.post(upload, json=manifest).status_code == 200
        assert client.post(upload, json={**manifest, "instruction": "different"}).status_code == 409
        assert client.get(url).json()["instruction"] == manifest["instruction"]
        assert discovery.search(companion, state, "review notes") == []
        assert client.put(url, json=grant).status_code == 200
        assert discovery.search(companion, state, "review notes")[0]["id"] == cap
        assert discovery.describe(companion, state, cap)["kind"] == "skill"
        assert discovery.search(projects[1][1], state, "review notes") == []
        start = client.post(url.split("/capabilities/")[0] + "/jobs", json={"operation": cap})
        assert start.status_code == 422 and not jobs.list_jobs(companion)
        assert client.post(upload, json={**manifest, "version": 2}).status_code == 200
        assert discovery.search(companion, state, "review notes") == []
        assert client.put(url, json={**grant, "version": 2}).status_code == 409
        assert client.put(url, json={**grant, "expected": 1, "version": 2}).status_code == 200
        assert client.put(url, json={**grant, "enabled": False, "version": 2, "expected": 2}).status_code == 200
        assert discovery.search(companion, state, "review notes") == []


def test_local_provider_through_stdio(world, tmp_path, monkeypatch):
    state, projects, _ = world
    product, companion = projects[0]
    name = "bb_text_stats"
    source = EXAMPLES / "text-stats"
    manifest = example("text-stats/operation.json")
    cid = manifest["id"]
    library._providers.cache_clear()
    try:
        library.import_manifest(state, library.CapabilityManifest(**manifest))
        assert next(row for row in discovery.inventory(companion, state) if row["id"] == cid)["problem"]
        with pytest.raises(ValueError, match="local.text-stats.v1"):
            discovery.set_access(companion, state, cid, 1, True, None)
        assert not discovery.search(companion, state, "count words")
        # Build the example from a disposable copy using only this interpreter's local build tools.
        site = tmp_path / "example-site"
        package = tmp_path / "example-src"
        wheels = tmp_path / "wheels"
        shutil.copytree(source, package)
        env = dict(os.environ, PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1")
        subprocess.run([sys.executable, "-B", "-m", "pip", "wheel", "--no-index", "--no-deps",
                        "--no-build-isolation", "--no-cache-dir", "--wheel-dir", str(wheels), str(package)],
                       check=True, env=env, timeout=90)
        wheel, = wheels.glob("*.whl")
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(site)
        monkeypatch.syspath_prepend(str(site))
        library._providers.cache_clear()
        (product / "words.txt").write_text("one two\n\nthree\n", encoding="utf-8")
        app = create_app(state / "bb.db")
        with owner_client(app) as client:
            project = next(x["id"] for x in client.get("/api/connected").json()
                           if Path(x["companion"]).resolve() == companion.resolve())
            path = f"/api/connected/{project}"
            grant = {"version": 1, "enabled": True, "expected": None}
            assert client.put(path + "/capabilities/" + cid, json=grant).status_code == 200
            assert name not in sys.modules
            assert discovery.search(companion, state, "count words")[0]["id"] == cid
            assert name not in sys.modules
            schema = client.get(path + "/capabilities/" + cid + "/workbench").json()["operations"][0]
            assert "bb_text_stats_run" not in sys.modules
            assert discovery.search(projects[1][1], state, "count words") == []

            async def wire():
                env = {k: os.environ[k] for k in ("USERPROFILE", "HOME", "TEMP", "TMP") if k in os.environ}
                env.update(PYTHONPATH=str(site), BUILDBIBLE_STATE_DIR=str(state), PYTHONDONTWRITEBYTECODE="1")
                params = StdioServerParameters(command=sys.executable, env=env, args=["-B",
                    str(ROOT / "tools/buildbible_entry.py"), "mcp", str(companion), "--agent", "demo", "--discovery"])
                async with stdio_client(params) as streams, ClientSession(*streams) as session:
                    await session.initialize()
                    async def call(tool, **kw):
                        result = await session.call_tool(tool, kw)
                        assert not result.model_dump(by_alias=True)["isError"], result.content
                        return result.content[0].text
                    cards = json.loads(await call("search_capabilities", query="count words"))
                    assert cards[0]["id"] == cid and "instruction" not in cards[0]
                    opened = json.loads(await call("describe_capability", capability=cid))
                    assert opened.pop("instruction") == manifest["instruction"] and opened == schema
                    ref = (await call("import_asset", asset="document", path="words.txt")).split()[0]
                    request = {"operation": cid, "inputs": {"document": ref}, "params": {"count_blank_lines": False}}
                    assert (await session.call_tool("start_job", request)).model_dump(by_alias=True)["isError"]
                    assert (await session.call_tool("start_job", {**request, "version": 2})).model_dump(by_alias=True)["isError"]
                    assert not jobs.list_jobs(companion)
                    line = await call("start_job", **request, version=1)
                    job = line.split()[0]
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        receipt = await call("job_status", job_id=job)
                        if "[preview]" in receipt:
                            break
                        assert "[failed]" not in receipt, receipt
                        await asyncio.sleep(.2)
                    result = jobs.job_state(companion, job)
                    assert result["status"] == "preview"
                    report = companion / "jobs" / job / result["outputs"]["report"]["file"]
                    assert json.loads(report.read_bytes()) == {"words": 3, "lines": 2}
                    assert client.put(path + "/capabilities/" + cid, json={**grant, "enabled": False, "expected": 1}).status_code == 200
                    assert (await session.call_tool("start_job", {**request, "version": 1})).model_dump(by_alias=True)["isError"]
                    assert len(jobs.list_jobs(companion, operation=cid)) == 1
                    keep = client.post(path + f"/jobs/{job}/keep", json={"output": "report", "asset": "word-report"})
                    assert keep.status_code == 201, keep.text
            asyncio.run(wire())
    finally:
        library._providers.cache_clear()
        sys.modules.pop(name, None)


def test_workbench_reload_refreshes_capability_providers_without_changing_grants(world, tmp_path, monkeypatch):
    state, projects, _ = world
    companion = projects[0][1]
    site = tmp_path / "plugin-site"
    site.mkdir()
    module = "bb_refresh_example"
    dist = site / "bb_refresh_example-0.1.0.dist-info"
    config = site / "refresh-labels.json"
    manifest = {
        "id": "local.refresh-example", "version": 1, "kind": "operation",
        "title": "Example reload", "summary": "Read updated workbench metadata",
        "tags": "example refresh", "distribution": "bb-refresh-example", "instruction": "Test guide",
    }
    cid = manifest["id"]
    original_grants = library.grants(state, companion)

    def install(version, label):
        dist.mkdir(exist_ok=True)
        (dist / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: bb-refresh-example\nVersion: 0.1.0\n", encoding="utf-8",
        )
        config.write_text(json.dumps({"version": version, "label": label}), encoding="utf-8")
        (dist / "entry_points.txt").write_text(
            f"[buildbible.workbench]\nexample = {module}\n"
            f"[buildbible.capability]\n{cid}.v{version} = {module}:make_operation\n",
            encoding="utf-8",
        )
        (site / (module + ".py")).write_text(
            "import json\nfrom pathlib import Path\n"
            "from pydantic import BaseModel\nfrom buildbible.onboarding import jobs\n"
            "class Params(BaseModel):\n    count: int = 0\n"
            "settings = json.loads(Path(__file__).with_name('refresh-labels.json').read_bytes())\n"
            "def make_operation():\n"
            f"    return jobs.Operation({cid!r}, 'Example', [], Params, lambda *_: {{}},\n"
            "                          labels={'count': settings['label']}, version=settings['version'])\n"
            "jobs.register(make_operation())\n",
            encoding="utf-8",
        )

    monkeypatch.syspath_prepend(str(site))
    discovery.invalidate_provider_cache()
    try:
        app = create_app(state / "bb.db")
        with owner_client(app) as client:
            project = next(x["id"] for x in client.get("/api/connected").json()
                           if Path(x["companion"]).resolve() == companion.resolve())
            path = f"/api/connected/{project}"
            cap = path + "/capabilities/" + cid
            picked = cap + "/workbench"
            assert client.post("/api/capabilities/import", json=manifest).status_code == 200
            assert next(item for item in client.get(path + "/capabilities").json() if item["id"] == cid)["problem"]
            install(1, "First label")
            assert client.post("/api/workbench/reload").status_code == 200
            assert client.put(cap, json={"version": 1, "enabled": True, "expected": None}).status_code == 200
            assert client.get(picked).json()["operations"][0]["labels"]["count"] == "First label"

            install(1, "Updated label")
            assert client.post("/api/workbench/reload").status_code == 200
            assert client.get(picked).json()["operations"][0]["labels"]["count"] == "Updated label"
            assert library.grants(state, companion) == {**original_grants, cid: 1}

            install(2, "Version two")
            assert client.post("/api/capabilities/import", json={**manifest, "version": 2}).status_code == 200
            assert client.post("/api/workbench/reload").status_code == 200
            assert library.grants(state, companion) == {**original_grants, cid: 1}
            assert client.get(picked).status_code == 422
            assert client.put(cap, json={"version": 2, "enabled": True, "expected": 1}).status_code == 200
            operation = client.get(picked).json()["operations"][0]
            assert operation["version"] == 2 and operation["labels"]["count"] == "Version two"
            assert discovery.search(projects[1][1], state, "example refresh") == []
            stale = client.post(path + "/jobs", json={"operation": cid, "version": 1})
            assert stale.status_code == 409 and not jobs.list_jobs(companion)
    finally:
        discovery.invalidate_provider_cache()
        sys.modules.pop(module, None)
        jobs.OPERATIONS.pop(cid, None)
