"""A copy of another project inside the observed one (a vendored tree, a snapshot of a repository).

Its own AGENTS.md declares its own queue; that queue, its instructions and its tests belong to
that project. Before this, two identical copies looked like two live queues "declared by agents".
"""
from pathlib import Path

from buildbible.onboarding import observe_project, render_markdown
from buildbible.onboarding.adopt import propose_mapping, render_mapping


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _copy_of_other_project(root: Path, where: str) -> None:
    _write(root, f"{where}/AGENTS.md", "# Other project\n\nThe queue is `TASKS.md`.\n")
    _write(root, f"{where}/LICENSE", "MIT\n")
    _write(root, f"{where}/README.md", "# Other\n")
    _write(root, f"{where}/.gitignore", "*.pyc\n")
    _write(root, f"{where}/TASKS.md", "- [ ] a\n- [~] b\n- [x] c\n")
    _write(root, f"{where}/tests/test_other.py", "def test_x():\n    assert True\n")
    _write(root, f"{where}/src/Private/notes.md", "# source layout, not private docs\n")


def _project(root: Path, own_queue: bool) -> Path:
    _write(root, "AGENTS.md", "# This project\n\nWork is in `TASKS.md`.\n" if own_queue else "# This project\n")
    _write(root, "README.md", "# This\n")
    _write(root, "pyproject.toml", "[project]\nname = 'this'\n")
    _write(root, "tests/test_this.py", "def test_y():\n    assert True\n")
    if own_queue:
        _write(root, "TASKS.md", "- [ ] mine\n- [x] done\n")
    _copy_of_other_project(root, "research/copy-a")
    _copy_of_other_project(root, "research/copy-b")
    return root


def test_copies_of_another_project_are_not_this_projects_queues(tmp_path):
    report = observe_project(_project(tmp_path / "p", own_queue=False))

    assert [n["path"] for n in report["nested_projects"]] == ["research/copy-a", "research/copy-b"]
    queues = report["registers"]["queue"]
    assert [(q["path"], q["nested_in"], q["declared_in"]) for q in queues] == [
        ("research/copy-a/TASKS.md", "research/copy-a", []),
        ("research/copy-b/TASKS.md", "research/copy-b", []),
    ]
    question = next(q for q in report["owner_questions"] if q["topic"] == "queue")
    assert "вложенных проектов" in question["question"]
    assert "несколько живых очередей" not in question["question"]
    assert question["options"] == ["research/copy-a/TASKS.md ← вложенный проект research/copy-a",
                                   "research/copy-b/TASKS.md ← вложенный проект research/copy-b"]
    # The copies' tests and source folders are not this project's checks or private docs.
    assert report["pipeline"]["test_dirs"] == ["tests"]
    assert report["docs"]["private_roots"] == []
    instructions = {i["path"]: i.get("nested_in") for i in report["agent_setup"]["instructions"]}
    assert instructions == {"AGENTS.md": None, "research/copy-a/AGENTS.md": "research/copy-a",
                            "research/copy-b/AGENTS.md": "research/copy-b"}
    assert "## Вложенные проекты" in render_markdown(report)

    mapping = propose_mapping(report)
    assert mapping["queue"]["canonical"] is None
    assert {r["role"] for r in mapping["queue"]["registers"]} == {"nested"}
    assert mapping["owner_questions"][0]["topic"] == "queue"
    assert "вложенных проектов" in mapping["owner_questions"][0]["question"]
    assert "очередь вложенного проекта" in render_mapping(mapping, "p")


def test_the_projects_own_queue_is_not_contested_by_a_copy(tmp_path):
    report = observe_project(_project(tmp_path / "p", own_queue=True))

    by_path = {q["path"]: q for q in report["registers"]["queue"]}
    assert by_path["TASKS.md"]["declared_in"] == ["AGENTS.md"]
    # The root AGENTS.md names "TASKS.md": that is its own file, not the copies' files of the same name.
    assert by_path["research/copy-a/TASKS.md"]["declared_in"] == []
    assert not [q for q in report["owner_questions"] if q["topic"] == "queue"]

    mapping = propose_mapping(report)
    assert mapping["queue"]["canonical"] == "TASKS.md"
    roles = {r["path"]: r["role"] for r in mapping["queue"]["registers"]}
    assert roles == {"TASKS.md": "canonical", "research/copy-a/TASKS.md": "nested",
                     "research/copy-b/TASKS.md": "nested"}
    assert not [q for q in mapping["owner_questions"] if q["topic"] == "queue"]


def test_a_bare_folder_with_a_project_and_its_copy_is_left_to_the_owner(tmp_path):
    """No signs of a project at the top: which sub-folder is the project is not guessed."""
    root = tmp_path / "wrapper"
    _copy_of_other_project(root, "app")
    _copy_of_other_project(root, "app-checkpoint/app")
    report = observe_project(root)
    assert report["nested_projects"] == []
    assert report["pipeline"]["test_dirs"] == ["app-checkpoint/app/tests", "app/tests"]


def test_a_package_with_only_its_own_instructions_is_part_of_the_project(tmp_path):
    """A monorepo package with AGENTS.md and package.json has one sign, not a separate project."""
    root = tmp_path / "mono"
    _write(root, "AGENTS.md", "# Mono\n")
    _write(root, "packages/web/AGENTS.md", "# Web package\n")
    _write(root, "packages/web/package.json", "{}\n")
    _write(root, "packages/web/tests/a.test.js", "\n")
    report = observe_project(root)
    assert report["nested_projects"] == []
    assert report["pipeline"]["test_dirs"] == ["packages/web/tests"]


def test_the_agent_brief_does_not_send_agents_to_the_copies(tmp_path):
    from buildbible.onboarding.adopt import adopt_project
    from buildbible.onboarding.brief import build_brief, render_brief

    product = _project(tmp_path / "product", own_queue=True)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    brief = build_brief(companion)
    assert [i["path"] for i in brief["instructions"]] == ["AGENTS.md"]
    assert brief["queue"]["path"] == "TASKS.md"
    assert not [h for h in brief["hygiene"] if h["code"] == "many_live_queues"]
    text = render_brief(brief)
    assert "Очереди вложенных проектов, не этого" in text and "research/copy-a/TASKS.md" in text
    assert "прочитай `research/copy-a/AGENTS.md`" not in text


def test_what_copies_and_archives_carry_is_not_this_projects(tmp_path):
    root = _project(tmp_path / "p", own_queue=True)
    _write(root, "research/copy-a/Dockerfile", "FROM scratch\n")
    _write(root, "backups/legacy-1/Dockerfile", "FROM scratch\n")
    report = observe_project(root)
    assert "software.docker" not in {c["id"] for c in report["components"]}
    _write(root, "Dockerfile", "FROM scratch\n")
    found = {c["id"]: c for c in observe_project(root)["components"]}
    assert [e["path"] for e in found["software.docker"]["evidence"]] == ["Dockerfile"]


def test_pytest_is_proposed_in_the_folder_of_its_configuration(tmp_path):
    import json

    from buildbible.onboarding import checks

    root = tmp_path / "p"
    _write(root, "AGENTS.md", "# This project\n")
    _write(root, "tests/run_all.py", "print('scripts, not pytest')\n")
    _write(root, "tool/pyproject.toml", "[project]\nname = 'tool'\n")
    _write(root, "tool/tests/test_tool.py", "def test_t():\n    assert True\n")
    companion = tmp_path / "companion"
    _write(companion, "onboarding/observe.json", json.dumps(observe_project(root), ensure_ascii=False))
    pytest_checks = [(c["title"], c["cwd"]) for c in checks.propose(companion) if "pytest" in c["argv"]]
    assert pytest_checks == [("Тесты pytest в tool", "tool")]
