"""Run with -s to see measured payload sizes and timings on isolated projects."""
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image
from test_mcp_server import _field

from buildbible.extensions import locale_client as pilot
from buildbible.onboarding import agent_setup, discovery, jobs, mcp_server
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.proctree import pid_alive
from buildbible.server.app import create_app
from conftest import owner_client


SHEET = "contact-sheet.v1"
LOCALE = "locale-check.v1"
QUERIES = {"контакт-лист": SHEET, "storyboard": SHEET, "PNG grid": SHEET,
           "проверка локализаций": LOCALE, "placeholders": LOCALE, "missing keys": LOCALE}



def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    monkeypatch.setenv("BUILDBIBLE_MCP_PROFILE", "discovery")
    fixtures = []
    for name, original, translated in (
        ("menu", {"hello": "Hello {name}", "bye": "Bye"}, {"hello": "Привет", "new": "Новое"}),
        ("device", {"speed": "Speed {rpm}"}, {"speed": "Скорость {rpm}"}),
    ):
        product, companion = tmp_path / name, tmp_path / (name + "-bb")
        product.mkdir()
        for slot, color in (("first", "red"), ("second", "blue")):
            Image.new("RGB", (40, 30), color).save(product / (slot + ".png"))
        (product / "reference.json").write_bytes(encode(original))
        (product / "translation.json").write_bytes(encode(translated))
        adopt_project(product, companion, db_path=state / "bb.db")
        fixtures.append((product, companion))
    grants_path = state / "workbench" / "discovery-grants.json"
    grants_path.parent.mkdir(exist_ok=True)
    grants_path.write_bytes(encode({"format": 1, "companions": {
        str(companion.resolve()): {SHEET: 1, LOCALE: 1} for _, companion in fixtures}}))
    return state, fixtures, grants_path


def refs(companion, names):
    result = {}
    for name in names:
        suffix = ".png" if name in ("first", "second") else ".json"
        asset = jobs.import_asset(companion, "owner", name, "product", name + suffix)
        result[name] = name + "@" + asset["sha"]
    return result


def test_search_open_and_policy(world, monkeypatch):
    state, projects, grants = world
    companion = projects[0][1]
    calls = []
    def forbidden_tree(*args):
        calls.append(args)
        raise AssertionError("Unexpected child")
    monkeypatch.setattr(jobs, "Tree", forbidden_tree)
    server = mcp_server.build_server(companion, "pilot")
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert names == {"agent_entry", "search_capabilities", "describe_capability", "import_asset", "list_assets",
                     "start_job", "job_status", "cancel_job", "skill_catalog", "read_skill"}
    for client in ("claude", "codex"):
        planned = agent_setup.plan(companion, "pilot", client, home=state / "dry-run-home")
        skills = [a["what"] for a in planned["actions"] if a["what"].startswith("skill ")]
        assert skills == ["skill buildbible-discovery"]
        assert "--discovery" in str(planned["actions"])
        assert not (state / "dry-run-home").exists()
    assert discovery.search(companion, state, "") == []
    assert len(discovery.search(companion, state, "locale PNG")) == 2
    for query, expected in QUERIES.items():
        cards = discovery.search(companion, state, query)
        assert cards[0]["id"] == expected and len(cards) <= 3
        assert set(cards[0]) == {"id", "title", "version", "summary"}
        description = discovery.describe(companion, state, expected)
        other = LOCALE if expected == SHEET else SHEET
        assert discovery.describe(companion, state, other)["instruction"] not in json.dumps(description)
    assert not calls and not jobs.list_jobs(companion)
    with monkeypatch.context() as guard:
        guides = []
        read = Path.read_text

        def observe(path, *args, **kwargs):
            if path.parent.name == "capability_guides":
                guides.append(path.stem)
            return read(path, *args, **kwargs)

        guard.setattr(Path, "read_text", observe)
        discovery.search(companion, state, "png")
        assert not guides
        discovery.describe(companion, state, SHEET)
        assert guides == [SHEET]
    with pytest.raises(ValueError, match="Bad parameters"):
        jobs.start_job(companion, "owner", SHEET, {"first": "fake"}, {"columns": "2"}, state_dir=state)
    with pytest.raises(ValueError, match="Bad parameters"):
        jobs.start_job(companion, "owner", SHEET, {"first": "fake"}, {"command": "ignored"}, state_dir=state)
    with pytest.raises(ValueError, match="needs inputs"):
        jobs.start_job(companion, "owner", LOCALE, {}, {}, state_dir=state)
    with monkeypatch.context() as host:
        host.setattr(discovery, "find_spec", lambda module: None)
        assert discovery.search(companion, state, "png") == []
        with pytest.raises(ValueError, match="unavailable"):
            jobs.start_job(companion, "owner", SHEET, {}, {}, state_dir=state)
    grants.write_bytes(encode({"format": 1, "companions": {str(projects[1][1].resolve()): {SHEET: 1}}}))
    assert discovery.search(companion, state, "png") == []
    assert discovery.search(projects[1][1], state, "png")[0]["id"] == SHEET
    with pytest.raises(ValueError, match="unavailable"):
        discovery.describe(companion, state, SHEET)
    with pytest.raises(ValueError, match="unavailable"):
        jobs.start_job(companion, "owner", SHEET, {}, {}, state_dir=state)
    monkeypatch.setattr(discovery, "catalog", lambda: {})
    with pytest.raises(ValueError, match="unavailable"):
        jobs.start_job(companion, "owner", LOCALE, {}, {}, state_dir=state)
    assert not calls and not jobs.list_jobs(companion)


def test_child_lifecycle_and_failure(world, monkeypatch, tmp_path):
    state, projects, _ = world
    product, companion = projects[0]
    trees = []
    original = jobs.Tree
    def watch(argv, cwd, env):
        tree = original(argv, cwd, env)
        trees.append((tree, argv))
        return tree
    monkeypatch.setattr(jobs, "Tree", watch)
    inputs = refs(companion, ["first", "second"])
    job = jobs.start_job(companion, "owner", SHEET, inputs, {}, state_dir=state)
    assert job["status"] == "preview" and not trees
    (product / "translation.json").write_text("[]", encoding="utf-8")
    inputs = refs(companion, ["reference", "translation"])
    job = jobs.start_job(companion, "owner", LOCALE, inputs, {}, state_dir=state)
    assert job["status"] == "failed" and "flat JSON" in str(job)
    assert len(trees) == 1 and str(pilot.ADAPTER) in trees[0][1]
    assert not pid_alive(trees[0][0].pid)
    silent = tmp_path / "silent.py"  # never answers: a quick machine would finish the real one before any limit
    silent.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    monkeypatch.setattr(pilot, "ADAPTER", silent)
    monkeypatch.setattr(pilot, "ADAPTER_TIMEOUT", 0.3)
    job = jobs.start_job(companion, "owner", LOCALE, inputs, {}, state_dir=state)
    assert job["status"] == "failed" and "did not finish" in str(job)
    assert len(trees) == 2 and not pid_alive(trees[1][0].pid)


async def _wire(state, product, companion, operations):
    cmd = agent_setup.cli_argv(sys.executable)
    params = StdioServerParameters(command=cmd[0], args=cmd[1:] + ["mcp", str(companion), "--agent", "pilot", "--discovery"],
                                  env={key: os.environ[key] for key in
                                       ("BUILDBIBLE_STATE_DIR", "USERPROFILE",
                                        "HOME", "TEMP", "TMP", "PYTHONDONTWRITEBYTECODE") if key in os.environ})
    cold = time.perf_counter()
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        startup_ms = (time.perf_counter() - cold) * 1000
        async def call(name, **arguments):
            result = await session.call_tool(name, arguments)
            assert not _field(result, "isError"), result.content
            return result.content[0].text
        first = time.perf_counter()
        cards = json.loads(await call("search_capabilities", query="png"))
        first_ms = (time.perf_counter() - first) * 1000
        assert cards[0]["id"] == SHEET
        times = []
        for query, expected in QUERIES.items():
            for _ in range(2):
                tic = time.perf_counter()
                result = json.loads(await call("search_capabilities", query=query))
                times.append((time.perf_counter() - tic) * 1000)
                assert result[0]["id"] == expected
        eager = []
        for capability, names, output in ((SHEET, ("first", "second"), "sheet"),
                                           (LOCALE, ("reference", "translation"), "report")):
            detail = json.loads(await call("describe_capability", capability=capability))
            assert {k: v for k, v in detail.items() if k != "instruction"} == operations[capability]
            eager.append(detail)
            inputs = {}
            for name in names:
                suffix = ".png" if capability == SHEET else ".json"
                imported = await call("import_asset", asset=name, path=name + suffix)
                inputs[name] = imported.split(" ", 1)[0]
            started = await call("start_job", operation=capability, inputs=inputs, params={})
            job_id = started.split()[0]
            deadline = time.monotonic() + 65
            while time.monotonic() < deadline:
                status = await call("job_status", job_id=job_id)
                if "[preview]" in status:
                    break
                assert "[failed]" not in status, status
                await asyncio.sleep(0.15)
            else:
                pytest.fail("MCP job did not finish")
            job = jobs.job_state(companion, job_id)
            path = companion / "jobs" / job_id / job["outputs"][output]["file"]
            if capability == SHEET:
                with Image.open(path) as image:
                    assert image.getpixel((1, 1)) == (255, 0, 0)
                    assert image.getpixel((241, 1)) == (0, 0, 255)
            else:
                findings = json.loads(path.read_bytes())["findings"]
                expected = ([{"key": "bye", "kind": "missing"}, {"key": "hello", "kind": "placeholders"},
                             {"key": "new", "kind": "extra"}] if product.name == "menu" else [])
                assert findings == expected
        tool_list = await session.list_tools()
        metrics = {"project": product.name, "startup_ms": round(startup_ms, 2),
                "first_search_ms": round(first_ms, 2), "warm_median_ms_12": round(statistics.median(times), 2),
                "top1": "6/6", "catalog_operations": len(operations),
                "http_operation_catalog_bytes": len(encode(list(operations.values()))),
                "eager_pilot_descriptions_bytes": len(encode(eager)), "card_bytes": len(encode(cards)),
                "selected_description_bytes": len(encode(eager[0])),
                "bootstrap_tool_count": len(tool_list.tools),
                "bootstrap_tool_json_bytes": len(encode([t.model_dump(exclude_none=True, by_alias=True)
                                                         for t in tool_list.tools]))}

    # Same entry point and transport, fresh default-profile process.
    baseline_params = params.model_copy(update={"args": params.args[:-1]})
    before = time.perf_counter()
    async with stdio_client(baseline_params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        metrics["legacy_startup_ms"] = round((time.perf_counter() - before) * 1000, 2)
        all_tools = (await session.list_tools()).tools
        metrics["legacy_tool_count"] = len(all_tools)
        metrics["legacy_tool_json_bytes"] = len(encode([t.model_dump(exclude_none=True, by_alias=True)
                                                        for t in all_tools]))
        before = time.perf_counter()
        listing = await session.call_tool("list_operations", {})
        metrics["legacy_list_ms"] = round((time.perf_counter() - before) * 1000, 2)
        assert not _field(listing, "isError")
        summary = listing.content[0].text
        assert SHEET in summary and LOCALE in summary
        metrics["legacy_list_text_bytes"] = len(summary.encode("utf-8"))
    return metrics


def test_demo_stdio_and_studio_http(world):
    state, projects, _ = world
    app = create_app(state / "bb.db")
    with owner_client(app) as client:
        connected = client.get("/api/connected").json()
        for product, companion in projects:
            before = {p.name: p.read_bytes() for p in product.iterdir() if p.is_file()}
            match = next(row for row in connected if Path(row["companion"]).resolve() == companion.resolve())
            url = "/api/connected/" + match["id"] + "/workbench"
            assert TestClient(app).get(url).status_code == 401
            response = client.get(url)
            assert response.status_code == 200, response.text
            operations = {row["id"]: row for row in response.json()["operations"]}
            print("DISCOVERY_METRICS", json.dumps(asyncio.run(_wire(state, product, companion, operations))))
            assert before == {p.name: p.read_bytes() for p in product.iterdir() if p.is_file()}


def test_cold_stages_and_revocation(world):
    state, projects, grants = world
    _, companion = projects[1]
    inputs = refs(companion, ["reference", "translation"])
    log = state / "stage-observations.jsonl"
    stages = {}
    implementations = {"locale_client", "sheet_action", "keyframes", "locale_adapter"}

    def snapshot(stage):
        rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        imports = [name.rsplit(".", 1)[-1] for kind, name in rows if kind == "import"]
        result = {"all_extensions": [name for kind, name in rows if kind == "import"],
                  "implementations": [name for name in imports if name in implementations],
                  "registry_imports": imports.count("discovery_pilot"),
                  "configure": [name for kind, name in rows if kind == "configure"],
                  "starts": [name for kind, name in rows if kind == "launch"]}
        stages[stage] = result
        return result

    async def run():
        params = StdioServerParameters(command=sys.executable, args=[
            "-B", str(Path(__file__).with_name("discovery_probe.py")), str(log),
            "mcp", str(companion), "--agent", "pilot", "--discovery"],
            env={"BUILDBIBLE_STATE_DIR": str(state), "PYTHONDONTWRITEBYTECODE": "1"})
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            snapshot("initialize")
            assert len((await session.list_tools()).tools) == 10
            snapshot("tools/list")
            entry = json.loads((await session.call_tool("agent_entry", {})).content[0].text)
            assert entry["scope"] == "discovery" and not entry["task_access"]
            assert "queue" not in entry and "project_brief" not in entry["available_tools"]
            assert entry["next_action"]["tool"] == "search_capabilities"
            blocked = await session.call_tool("agent_entry", {"task_id": "T1"})
            assert _field(blocked, "isError")
            cards = await session.call_tool("search_capabilities", {"query": "translation i18n"})
            assert json.loads(cards.content[0].text)[0]["id"] == LOCALE
            snapshot("find")
            detail = await session.call_tool("describe_capability", {"capability": LOCALE})
            assert json.loads(detail.content[0].text)["id"] == LOCALE
            snapshot("describe")
            request = {"operation": LOCALE, "inputs": inputs}
            bad = await session.call_tool("start_job", {**request, "params": {"placeholders": "yes"}})
            assert _field(bad, "isError")
            snapshot("invalid")
            for stage in stages.values():
                assert not stage["implementations"] and not stage["configure"] and not stage["starts"]
            registry = ["buildbible.extensions.workbench", "buildbible.extensions.workbench.discovery_pilot"]
            for name in ("initialize", "tools/list", "find"):
                assert stages[name]["all_extensions"] == []
            for name in ("describe", "invalid"):
                assert stages[name]["all_extensions"] == registry
            assert stages["find"]["registry_imports"] == 0
            assert stages["describe"]["registry_imports"] == 1
            assert not jobs.list_jobs(companion)
            started = await session.call_tool("start_job", request)
            assert not _field(started, "isError")
            job_id = started.content[0].text.split()[0]
            deadline = time.monotonic() + 65
            while time.monotonic() < deadline:
                status = await session.call_tool("job_status", {"job_id": job_id})
                line = status.content[0].text
                assert "[failed]" not in line, line
                if "[preview]" in line:
                    break
                await asyncio.sleep(0.25)
            job = jobs.job_state(companion, job_id)
            assert job["status"] == "preview", job
            report = companion / "jobs" / job_id / job["outputs"]["report"]["file"]
            assert json.loads(report.read_bytes()) == {"findings": []}
            valid = snapshot("valid")
            assert valid["all_extensions"] == registry + ["buildbible.extensions.locale_client"]
            assert valid["starts"] == ["locale_adapter.py"]
            assert valid["implementations"] == ["locale_client"] and not valid["configure"]
            grants.write_bytes(encode({"format": 1, "companions": {}}))
            denied = await session.call_tool("start_job", request)
            assert _field(denied, "isError") and "unavailable" in denied.content[0].text
            assert snapshot("revoked") == valid
            assert len(jobs.list_jobs(companion)) == 1

    asyncio.run(run())
    print("DISCOVERY_STAGES", json.dumps(stages))


def test_child_with_standard_mcp_client(world):
    _, projects, _ = world
    product, companion = projects[1]
    output = companion / "sdk-preview.json"

    async def call_child():
        params = StdioServerParameters(command=sys.executable,
                                      args=["-I", "-S", "-B", str(pilot.ADAPTER),
                                            str(product / "reference.json"), str(product / "translation.json"),
                                            str(output)])
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            hello = await session.initialize()
            assert _field(hello, "protocolVersion") == "2025-03-26"
            assert [tool.name for tool in (await session.list_tools()).tools] == ["compare"]
            result = await session.call_tool("compare", {"placeholders": True})
            assert not _field(result, "isError") and result.content[0].text == "0 findings"

    asyncio.run(call_child())
    assert json.loads(output.read_bytes()) == {"findings": []}


def test_adapter_rejects_malformed_frames(tmp_path, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace
    from buildbible.extensions import locale_adapter

    frames = [b"{",
              encode({"jsonrpc": "2.0", "id": 1}),
              encode({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}})]
    output = BytesIO()
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(b"\n".join(frames) + b"\n")))
        patch.setattr(sys, "stdout", SimpleNamespace(buffer=output))
        locale_adapter.main(tmp_path / "ref", tmp_path / "translation", tmp_path / "report")
    errors = [json.loads(line)["error"]["code"] for line in output.getvalue().splitlines()]
    assert errors == [-32700, -32600, -32602]
    assert not (tmp_path / "report").exists()
