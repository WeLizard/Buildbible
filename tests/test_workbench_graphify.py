import json
from copy import deepcopy
from pathlib import Path

import pytest

from buildbible.onboarding import jobs, services


def _register_product(companion, product):
    project = companion / ".buildbible" / "project.json"
    project.parent.mkdir(parents=True)
    project.write_text(json.dumps({"sources": [{"source_id": "product", "uri_or_path": str(product)}]}),
                       encoding="utf-8")


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    product = tmp_path / "product"
    product.mkdir()
    source = product / "walk.py"
    source.write_text("def walk(): pass\n", encoding="utf-8")
    (product / "scene.js").write_text("export function scene() {}\n", encoding="utf-8")
    (product / "private.py").write_text("def private(): pass\n", encoding="utf-8")
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    (sibling / "Locomotion.cs").write_text("class Locomotion {}\n", encoding="utf-8")
    (sibling / "card.json").write_text(
        '{\n  "old": {"id": "walk"},\n  "current": {\n    "id": "walk"\n  }\n}', encoding="utf-8")
    state = tmp_path / "state"
    config = tmp_path / "config.json"
    spec = {
        "product": str(product),
        "sources": {"app": {"root": str(product), "files": ["walk.py", "scene.js"]},
                    "engine": {"root": str(sibling), "files": ["Locomotion.cs", "card.json"]}},
        "links": [{"label": "Связь с компонентом", "seed": "walk", "terms": ["ходьба", "walk"],
                   "evidence": [{"source": "engine", "path": "card.json", "contains": '"id": "walk"',
                                 "after": '"current": {', "within_lines": 2},
                                {"source": "engine", "path": "Locomotion.cs", "contains": "class Locomotion"}]}],
    }
    config.write_text(json.dumps(spec), encoding="utf-8")
    executable = tmp_path / "graphify.exe"
    executable.touch()
    services.set_runtime(state, "graphify", {"executable": str(executable), "config": str(config), "version": "0.9.100"})
    companion = tmp_path / "companion"
    _register_product(companion, product)

    calls = []

    def run(argv, *, cwd, env, timeout):
        assert cwd.is_relative_to(state)
        assert env["GRAPHIFY_NO_AUTO_REFRESH"] == "1"
        assert "ANTHROPIC_API_KEY" not in env
        assert argv[0] == str(executable)
        calls.append(argv)
        if argv[1] == "--version":
            return jobs.ProgramResult(0, "graphify 0.9.100")
        if argv[1] == "extract":
            assert "--code-only" in argv and "--no-cluster" in argv
            assert "--backend" not in argv
            stage = Path(argv[2])
            assert {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()} == {
                "app/scene.js", "app/walk.py", "engine/Locomotion.cs"}
            dest = Path(argv[argv.index("--out") + 1]) / "graphify-out" / "graph.json"
            dest.parent.mkdir(parents=True)
            dest.write_text(json.dumps({"nodes": [{"id": "walk", "source_file": str(stage / "app" / "walk.py")}], "links": []}),
                            encoding="utf-8")
        if argv[1] == "query":
            assert argv[2] == "Где ходьба?"
            assert argv[argv.index("--seed") + 1] == "walk"
            assert Path(argv[argv.index("--graph") + 1]).is_file()
        return jobs.ProgramResult(0, "app/walk.py:1")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "do not inherit")
    monkeypatch.setattr(jobs, "run_program", run)
    monkeypatch.setattr(jobs, "OPERATIONS", dict(jobs.OPERATIONS))
    monkeypatch.setattr(jobs, "LOAD_ERRORS", {})
    monkeypatch.setattr(jobs, "TOOLS", dict(jobs.TOOLS))
    return product, source, sibling, state, companion, config, spec, calls


def test_query_rebuilds_only_when_approved_code_changes(pilot):
    product, source, sibling, state, companion, _, _, calls = pilot
    jobs.load_operations(state)
    assert "graphify-query" in {operation["id"] for operation in jobs.describe_operations(product, scoped=True)}
    assert "graphify-query" not in {operation["id"] for operation in jobs.describe_operations(sibling, scoped=True)}

    def query(seed=None):
        reply = jobs.start_job(companion, "agent:test", "graphify-query", {},
                               {"query": "Где ходьба?", "seed": seed})
        assert reply["status"] == "preview", reply
        result = companion / "jobs" / reply["id"] / "out" / "report.json"
        return json.loads(result.read_text(encoding="utf-8"))

    first = query()
    assert first["index"]["rebuilt"] is True
    assert first["index"]["files"] == ["app/walk.py"]
    assert first["index"]["missing_files"] == ["app/scene.js", "engine/Locomotion.cs"]
    assert first["graphify"]["seed"] == "walk"
    assert first["graphify"]["text"] == "app/walk.py:1"
    assert first["links"][0]["evidence"][0]["line"] == 4
    assert first["links"][0]["evidence"][0]["context"]["line"] == 3
    cached = query()["index"]
    assert cached["rebuilt"] is False
    assert cached["files"] == ["app/walk.py"]
    (sibling / "card.json").write_text('{"id":"changed"}', encoding="utf-8")
    changed_evidence = query("walk")
    assert changed_evidence["links"] == []
    assert changed_evidence["index"]["rebuilt"] is False
    source.write_text("def walk(): return 1\n", encoding="utf-8")
    assert query("walk")["index"]["rebuilt"] is True
    assert [argv[1] for argv in calls].count("extract") == 2
    assert not (product / "graphify-out").exists()
    assert not (sibling / "graphify-out").exists()


def test_allowlist_rejects_paths_outside_the_source(pilot):
    _, _, _, state, _, config, spec, calls = pilot
    spec["sources"]["app"]["files"] = ["../sibling/Locomotion.cs"]
    config.write_text(json.dumps(spec), encoding="utf-8")
    jobs.load_operations(state)
    assert "graphify-query" not in jobs.OPERATIONS
    error = jobs.LOAD_ERRORS["buildbible.extensions.workbench.graphify"]
    assert "../sibling/Locomotion.cs" in error
    assert not calls


def test_report_fits_the_profile_mcp_output_limit(pilot):
    _, source, _, state, companion, config, spec, _ = pilot
    long_line = "# " + "ю" * 600
    source.write_text(long_line + "\ndef walk(): pass\n", encoding="utf-8")
    spec["links"] = [
        {"label": f"{i} " + "Ш" * 460, "terms": ["ходьба"], "seed": "walk",
         "evidence": [{"source": "app", "path": "walk.py", "contains": "# ю"}]}
        for i in range(100)
    ]
    config.write_text(json.dumps(spec), encoding="utf-8")
    jobs.load_operations(state)
    reply = jobs.start_job(companion, "agent:test", "graphify-query", {}, {"query": "Где ходьба?"})
    assert reply["status"] == "preview", reply
    report = (companion / "jobs" / reply["id"] / "out" / "report.json").read_bytes()
    assert len(report) <= 64 * 1024
    parsed = json.loads(report)
    assert parsed["links"]
    assert len(parsed["links"]) + parsed["omitted"]["links"] == 100


def test_configured_projects_have_independent_indexes(pilot):
    product, _, sibling, state, companion, config, spec, calls = pilot
    second_product = product.with_name("second-product")
    second_product.mkdir()
    (second_product / "walk.py").write_text("def walk(): return 2\n", encoding="utf-8")
    (second_product / "scene.js").write_bytes((product / "scene.js").read_bytes())
    second_companion = companion.with_name("second-companion")
    unrelated_companion = companion.with_name("unconfigured-companion")
    _register_product(second_companion, second_product)
    _register_product(unrelated_companion, sibling)
    second = deepcopy(spec)
    second["product"] = second["sources"]["app"]["root"] = str(second_product)
    config.write_text(json.dumps({"profiles": [spec, second]}), encoding="utf-8")

    jobs.load_operations(state)
    for configured in (product, second_product):
        assert "graphify-query" in {
            operation["id"] for operation in jobs.describe_operations(configured, scoped=True)
        }
    assert "graphify-query" not in {
        operation["id"] for operation in jobs.describe_operations(sibling, scoped=True)
    }

    def query(target):
        reply = jobs.start_job(target, "agent:test", "graphify-query", {}, {"query": "Где ходьба?"})
        assert reply["status"] == "preview", reply
        result = target / "jobs" / reply["id"] / "out" / "report.json"
        return json.loads(result.read_bytes())

    with pytest.raises(ValueError, match="принадлежит другому проекту"):
        query(unrelated_companion)
    missing_source = companion.with_name("missing-product-source")
    rejected = jobs.start_job(missing_source, "agent:test", "graphify-query", {}, {"query": "Где ходьба?"})
    assert rejected["status"] == "failed", rejected
    assert "Graphify" in rejected["error"]
    assert not calls

    first_report = query(companion)
    second_report = query(second_companion)
    assert first_report["sources"]["app"] == str(product)
    assert second_report["sources"]["app"] == str(second_product)
    assert first_report["index"]["fingerprint"] != second_report["index"]["fingerprint"]
    assert first_report["index"]["rebuilt"] and second_report["index"]["rebuilt"]
    assert query(companion)["index"]["rebuilt"] is False
    assert query(second_companion)["index"]["rebuilt"] is False
    graph_paths = [Path(argv[argv.index("--graph") + 1]) for argv in calls if argv[1] == "query"]
    assert graph_paths[0] != graph_paths[1]
    assert graph_paths[2:] == graph_paths[:2]
    assert all(path.is_file() for path in graph_paths)
