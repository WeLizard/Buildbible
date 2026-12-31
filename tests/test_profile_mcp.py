"""The profile MCP selects registered companions and uses the existing workbench job contract."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from buildbible.onboarding.adopt import adopt_project
from test_capability_library import installed_text_stats_provider

SRC = Path(__file__).resolve().parents[1] / "src"
EDITOR = "C:/Tools/custom.exe" if os.name == "nt" else "/opt/tools/custom"
GRAPHIFY = "C:/Graphify/graphify.exe" if os.name == "nt" else "/opt/graphify/graphify"


def _text(result):
    return "".join(getattr(item, "text", "") for item in result.content)


def _make_product(root: Path, project_id: str, db_path: Path) -> tuple[Path, Path]:
    product = root / f"{project_id}-product"
    product.mkdir(parents=True)
    (product / "input.txt").write_text("hello from the product\n", encoding="utf-8")
    companion = root / f"{project_id}-companion"
    adopt_project(product, companion, project_id=project_id, name=project_id.title(), db_path=db_path)
    return product, companion


def _install_test_workbench(state_dir: Path, plugin_dir: Path, other_product: Path) -> None:
    plugin_dir.mkdir()
    dist_info = plugin_dir / "profile_test_workbench-1.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: profile-test-workbench\nVersion: 1.0\n", encoding="utf-8")
    (dist_info / "entry_points.txt").write_text(
        "[buildbible.workbench]\nprofile-test = profile_test_workbench\n", encoding="utf-8")
    (plugin_dir / "profile_test_workbench.py").write_text(
        """import json, os
from pathlib import Path
from pydantic import BaseModel
from buildbible.onboarding import jobs

PRODUCT = Path(os.environ['BB_TEST_PRODUCT']).resolve()
OTHER_PRODUCT = Path(os.environ['BB_TEST_OTHER_PRODUCT']).resolve()
class Params(BaseModel):
    query: str
def run(inputs, params, out):
    report = out / 'report.json'
    report.write_text(json.dumps({'query': params.query, 'answer': 'profile MCP reached the operation'}), encoding='utf-8')
    return {'report': report}
def configure(state_dir):
    jobs.register(jobs.Operation('profile-test-query', 'Поиск связей в коде графа', [], Params, run, ['report'],
                                  about='Ищет связи в коде графа по запросу', derives=True, product=PRODUCT))
    jobs.register_tool(jobs.Tool('profile-test-tool', 'Graph tools', 'Test workbench',
                                 ['profile-test-query'], product=PRODUCT))
    jobs.register(jobs.Operation('profile-test-other', 'Other project operation', [], Params, run, ['report'],
                                  about='Only registered for the other project', product=OTHER_PRODUCT))
""", encoding="utf-8")
async def _run_profile(state_dir: Path, product: Path, plugin_dir: Path, steps, project_ids=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    module_path = os.pathsep.join((str(SRC), str(plugin_dir)))
    env = {**os.environ, "PYTHONPATH": module_path, "BUILDBIBLE_STATE_DIR": str(state_dir),
           "BB_TEST_PRODUCT": str(product), "BB_TEST_OTHER_PRODUCT": os.environ["BB_TEST_OTHER_PRODUCT"]}
    args = ["-m", "buildbible.cli", "mcp-profile", "--agent", "codex"]
    for project_id in project_ids or ():
        args.extend(("--project", project_id))
    params = StdioServerParameters(
        command=sys.executable,
        args=args,
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await steps(session)


def test_profile_mcp_lists_scoped_tools_imports_assets_and_reads_job_json(tmp_path, monkeypatch):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    db_path = state_dir / "buildbible.db"
    product, companion = _make_product(tmp_path, "pilot", db_path)
    other_product, _ = _make_product(tmp_path, "other", db_path)
    _install_test_workbench(state_dir, tmp_path / "plugin", other_product)

    async def steps(session):
        tools = {tool.name for tool in (await session.list_tools()).tools}
        assert {"list_projects", "search_tools", "machine_tools", "search_operations", "list_assets", "import_asset", "start_job",
                "job_status", "read_job_output", "cancel_job"} <= tools

        projects = json.loads(_text(await session.call_tool("list_projects", {})))
        assert {row["project_id"] for row in projects["projects"]} == {"pilot", "other"}

        catalog = json.loads(_text(await session.call_tool("search_tools", {"query": "custom editor"})))
        custom = next(row for row in catalog["registered_services"] if row["id"] == "custom-editor")
        assert custom["executable"] == EDITOR and custom["registered"]
        host_tools = json.loads(_text(await session.call_tool("search_tools", {"query": "graphify"})))
        runtime = next(row for row in host_tools["runtimes"] if row["id"] == "graphify")
        assert runtime["paths"]["executable"] == GRAPHIFY
        assert "config" not in runtime["paths"] and "config_path" not in runtime["paths"]
        assert "secret" not in json.dumps(runtime).lower()

        listed = json.loads(_text(await session.call_tool("search_operations", {
            "query": "найти связи в коде", "tag": "граф", "limit": 10,
        })))
        operation = next((row for row in listed["operations"] if row["id"] == "profile-test-query"), None)
        assert operation is not None, listed
        assert operation["project_id"] == "pilot"
        assert operation["params_schema"]["properties"]["query"]["type"] == "string"
        assert "графа" in operation["tags"]
        assert operation["workbenches"][0]["id"] == "profile-test-tool"

        imported = json.loads(_text(await session.call_tool("import_asset", {
            "project_id": "pilot", "asset": "input", "path": "input.txt", "source": "product",
        })))
        assert len(imported["sha256"]) == 64
        assets = json.loads(_text(await session.call_tool("list_assets", {"project_id": "pilot"})))
        assert assets["assets"][0]["sha"] == imported["sha256"]

        started = json.loads(_text(await session.call_tool("start_job", {
            "project_id": "pilot", "operation": "profile-test-query", "params": {"query": "walk"},
            "key": "same-query",
        })))
        assert started["by"] == "agent:codex"
        assert started["operation"] == "profile-test-query"
        job_id = started["id"]
        for _ in range(60):
            state = json.loads(_text(await session.call_tool("job_status", {
                "project_id": "pilot", "job_id": job_id,
            })))
            if state["finished"]:
                break
            await asyncio.sleep(0.05)
        assert state["status"] == "preview", state
        result = json.loads(_text(await session.call_tool("read_job_output", {
            "project_id": "pilot", "job_id": job_id, "output": "report",
        })))
        assert result["content"] == {"query": "walk", "answer": "profile MCP reached the operation"}

        other = json.loads(_text(await session.call_tool("search_operations", {"project_id": "other"})))
        return tools, other, projects

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))
    monkeypatch.setenv("BB_TEST_PRODUCT", str(product))
    monkeypatch.setenv("BB_TEST_OTHER_PRODUCT", str(other_product))
    from buildbible.onboarding import services
    services.add(state_dir, "custom-editor", {
        "kind": "program", "title": "Custom editor",
        "start": {"argv": [EDITOR]},
    })
    services.set_runtime(state_dir, "graphify", {
        "executable": GRAPHIFY, "config_path": "https://user:secret@example.invalid/key",
        "api_secret": "do-not-return-this", "version": "1.2.3",
    })
    tools_result, other, projects = asyncio.run(
        _run_profile(state_dir, product, tmp_path / "plugin", steps))
    assert tools_result == {"agent_entry", "list_projects", "search_tools", "machine_tools", "search_operations", "list_assets", "import_asset",
                            "tool_help", "use_tool", "keep_output", "start_job", "job_status", "read_job_output", "cancel_job"}
    assert "profile-test-other" in {row["id"] for row in other["operations"]}
    assert all(row["project_id"] == "other" for row in other["operations"])

    async def restricted_steps(session):
        entry = json.loads(_text(await session.call_tool("agent_entry", {"project_id": "pilot"})))
        assert entry["scope"] == "profile" and not entry["task_access"]
        assert {row["project_id"] for row in entry["projects"]} == {"pilot"}
        assert entry["selected_project"]["project_id"] == "pilot"
        assert "take_task" not in entry["available_tools"] and "queue" not in entry
        assert set(entry["available_tools"]) == tools_result
        assert entry["available_tool_count"] == len(tools_result)
        bad = await session.call_tool("agent_entry", {"project_id": "other"})
        assert getattr(bad, "is_error", getattr(bad, "isError", None)) is True
        projects = json.loads(_text(await session.call_tool("list_projects", {})))
        assert {row["project_id"] for row in projects["projects"]} == {"pilot"}
        operations = json.loads(_text(await session.call_tool("search_operations", {})))
        assert operations["operations"]
        assert {row["project_id"] for row in operations["operations"]} == {"pilot"}
        assert all(row["id"] != "profile-test-other" for row in operations["operations"])

    asyncio.run(_run_profile(state_dir, product, tmp_path / "plugin", restricted_steps, ["pilot"]))


def test_what_the_memos_name_and_this_connection_lacks_is_said(tmp_path):
    """A memo is written once for every connection; the names only the project's own server has are listed under it."""
    import re

    from buildbible.onboarding import jobs, mcp_server, profile_mcp, tool_guides

    jobs.load_operations(None)
    companion = tmp_path / "companion"
    (companion / ".buildbible").mkdir(parents=True)
    (companion / ".buildbible" / "project.json").write_text('{"id": "x"}', encoding="utf-8")
    own = set(re.findall(r"@server\.tool\(\)\s+@_explained\s+def (\w+)", Path(mcp_server.__file__).read_text(encoding="utf-8")))
    here = set(re.findall(r"    def (\w+)\(", Path(profile_mcp.__file__).read_text(encoding="utf-8")))
    # A test by itself loads few tools; the memos of all the others lie in the extensions and are read from there.
    lying = sorted((Path(mcp_server.__file__).parents[1] / "extensions").glob("*/guides/*.md"))
    assert len(lying) > 10
    memos = "\n".join([e.guide for e in tool_guides.entries(companion)] + [p.read_text(encoding="utf-8") for p in lying])
    lacking = {name for name in own - here if re.search(rf"\b{name}\b", memos)}
    assert {"tool_help", "review_help", "world_map"} <= own  # the pattern still finds the server's tools
    assert lacking and lacking <= set(profile_mcp.PROJECT_SERVER_ONLY) <= own


def test_cli_exposes_profile_mcp_help():
    from buildbible.cli import main

    # argparse's help is the CLI-level contract; the stdio test above covers server transport.
    try:
        main(["mcp-profile", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("mcp-profile --help should exit through argparse")


@pytest.mark.parametrize("field,value", [
    ("id", "different-project"),
    ("root_path", "C:/unregistered/companion"),
])
def test_profile_mcp_refuses_manifest_that_disagrees_with_registry(tmp_path, monkeypatch, field, value):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    _, companion = _make_product(tmp_path, "pilot", state_dir / "buildbible.db")
    manifest = companion / ".buildbible" / "project.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data[field] = value
    manifest.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))

    from buildbible.onboarding.profile_mcp import ProfileWorkbench

    profile = ProfileWorkbench("codex")
    assert json.loads(profile.list_projects())["projects"] == []
    with pytest.raises(ValueError, match="Нет подключённого проекта"):
        profile._project("pilot")

def test_profile_mcp_without_product_keeps_general_ops_but_refuses_graphify(tmp_path, monkeypatch):
    from pydantic import BaseModel

    from buildbible.onboarding import jobs, services
    from buildbible.onboarding.profile_mcp import ProfileWorkbench

    state_dir = tmp_path / "state"
    db_path = state_dir / "buildbible.db"
    product, _ = _make_product(tmp_path, "linked", db_path)
    _, companion = _make_product(tmp_path, "no-product", db_path)
    manifest = companion / ".buildbible/project.json"
    definition = json.loads(manifest.read_bytes())
    definition["sources"] = [source for source in definition["sources"] if source["source_id"] != "product"]
    manifest.write_text(json.dumps(definition), encoding="utf-8")
    assert jobs.product_of(companion) is None

    executable = tmp_path / "graphify-test"
    executable.touch()
    config = tmp_path / "graphify.json"
    (product / "sample.py").write_text("value = 1\n", encoding="utf-8")
    config.write_text(json.dumps({
        "product": str(product),
        "sources": {"sample": {"root": str(product), "files": ["sample.py"]}},
        "links": [],
    }), encoding="utf-8")
    services.set_runtime(state_dir, "graphify", {
        "config": str(config), "executable": str(executable), "version": "0.9.100",
    })
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))
    monkeypatch.setattr(jobs, "OPERATIONS", dict(jobs.OPERATIONS))

    class Params(BaseModel):
        pass

    general = "profile-test-general"
    jobs.register(jobs.Operation(general, "General legacy test", [], Params, lambda *_: {}))
    profile = ProfileWorkbench("codex")
    shared = {row["id"] for row in json.loads(profile.search_operations("no-product"))["operations"]}
    linked = {row["id"] for row in json.loads(profile.search_operations("linked"))["operations"]}
    assert general in shared
    assert "graphify-query" in linked and "graphify-query" not in shared

    calls = []

    def start(*args, **kwargs):
        calls.append((args, kwargs))
        return {"operation": args[2], "status": "queued"}

    monkeypatch.setattr(jobs, "start_job", start)
    assert json.loads(profile.start_job("no-product", general))["operation"] == general
    assert calls[0][0][:3] == (companion, "agent:codex", general)
    with pytest.raises(ValueError, match="не зарегистрирована"):
        profile.start_job("no-product", "graphify-query", params={"query": "find source"})
    assert len(calls) == 1


def test_profile_mcp_versioned_provider_grants_and_stdio_result(tmp_path, monkeypatch, installed_text_stats_provider):
    from buildbible.onboarding import capability_library, discovery, jobs
    from buildbible.onboarding.profile_mcp import ProfileWorkbench

    site, manifest = installed_text_stats_provider
    cap = manifest["id"]
    state_dir = tmp_path / "state"
    db_path = state_dir / "buildbible.db"
    product_a, companion_a = _make_product(tmp_path, "project-a", db_path)
    product_b, _ = _make_product(tmp_path, "project-b", db_path)
    (product_a / "words.txt").write_text("one two\n\nthree\n", encoding="utf-8")
    capability_library.import_manifest(state_dir, capability_library.CapabilityManifest(**manifest))
    discovery.set_access(companion_a, state_dir, cap, 1, True, None)
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))
    monkeypatch.setenv("BB_TEST_OTHER_PRODUCT", str(product_b))

    everywhere = ProfileWorkbench("codex")
    global_rows = json.loads(everywhere.search_operations(operation_id=cap))["operations"]
    assert [(row["id"], row["version"], row["project_id"]) for row in global_rows] == [(cap, 1, "project-a")]

    profile = ProfileWorkbench("codex", ["project-a"])
    imported = json.loads(profile.import_asset("project-a", "document", "words.txt"))
    inputs = {"document": f"document@{imported['sha256']}"}
    args = {"project_id": "project-a", "operation": cap, "inputs": inputs,
            "params": {"count_blank_lines": False}}

    async def actual_provider(session):
        start = next(tool for tool in (await session.list_tools()).tools if tool.name == "start_job")
        schema = start.model_dump(by_alias=True)["inputSchema"]
        assert "version" in schema["properties"]
        listed = json.loads(_text(await session.call_tool("search_operations", {
            "project_id": "project-a", "operation_id": cap,
        })))
        assert listed["operations"][0]["version"] == 1
        for request in (args, {**args, "version": 2}):
            denied = await session.call_tool("start_job", request)
            assert denied.model_dump(by_alias=True)["isError"]
        unauthorized = await session.call_tool("start_job", {**args, "project_id": "project-b", "version": 1})
        assert unauthorized.model_dump(by_alias=True)["isError"]
        assert not jobs.list_jobs(companion_a)

        started = json.loads(_text(await session.call_tool("start_job", {**args, "version": 1})))
        for _ in range(100):
            state = json.loads(_text(await session.call_tool("job_status", {
                "project_id": "project-a", "job_id": started["id"],
            })))
            if state["finished"]:
                break
            await asyncio.sleep(.05)
        assert state["status"] == "preview", state
        return json.loads(_text(await session.call_tool("read_job_output", {
            "project_id": "project-a", "job_id": started["id"], "output": "report",
        })))

    report = asyncio.run(_run_profile(state_dir, product_a, site, actual_provider, ["project-a"]))
    assert report["content"] == {"words": 3, "lines": 2}

    discovery.set_access(companion_a, state_dir, cap, 1, False, 1)
    with monkeypatch.context() as guard:
        def unexpected(*_args, **_kwargs):
            pytest.fail("A denied capability reached Jobs")

        guard.setattr(jobs, "start_job", unexpected)
        with pytest.raises(ValueError, match="не зарегистрирована"):
            profile.start_job("project-a", cap, inputs=inputs, version=1)
