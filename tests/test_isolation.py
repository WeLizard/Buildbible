import pytest
from pathlib import Path
from buildbible.core.models import ProjectKind, TaskStatus, Actor, ActorRole
from buildbible.core.exceptions import ProjectCollisionError
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService


@pytest.fixture
def temp_workspace(tmp_path):
    db_path = tmp_path / "test_db.sqlite"
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)
    task_service = TaskService(proj_store)
    return {
        "root": tmp_path,
        "proj_service": proj_service,
        "task_service": task_service,
        "store": proj_store
    }


def test_two_neutral_projects_isolation(temp_workspace):
    ps: ProjectService = temp_workspace["proj_service"]
    ts: TaskService = temp_workspace["task_service"]
    root: Path = temp_workspace["root"]

    dir_a = root / "neutral_code_tool"
    dir_b = root / "neutral_bot_service"

    # 1. Create first project (Kind: Code, Kits: doc_core, code_app)
    proj_a = ps.create_project(
        project_id="code-tool",
        name="Neutral Code Tool",
        root_path=str(dir_a),
        kind=ProjectKind.CODE,
        kits=["code_app"]
    )
    assert dir_a.exists()
    assert (dir_a / "src").exists()
    assert (dir_a / "TASKS.md").exists()
    assert (dir_a / "README.md").exists()
    assert "code_app" in proj_a.kits

    # 2. Create second project (Kind: Bot, Kits: doc_core, bot_service)
    proj_b = ps.create_project(
        project_id="bot-service",
        name="Neutral Bot Service",
        root_path=str(dir_b),
        kind=ProjectKind.BOT,
        kits=["bot_service"]
    )
    assert dir_b.exists()
    assert (dir_b / "src/handlers").exists()
    assert (dir_b / "config/config.example.json").exists()
    assert "bot_service" in proj_b.kits

    # 3. Add task to project A
    task_a = ts.create_task(
        project_id="code-tool",
        title="Implement CLI arguments parsing",
        acceptance_criteria="All args tested"
    )

    # 4. Add task to project B
    task_b = ts.create_task(
        project_id="bot-service",
        title="Setup webhook listener",
        acceptance_criteria="Ping route responds 200"
    )

    # Verify tasks do not bleed into the other project
    tasks_a = ts.list_tasks("code-tool")
    tasks_b = ts.list_tasks("bot-service")

    titles_a = [t.title for t in tasks_a]
    titles_b = [t.title for t in tasks_b]

    assert "Implement CLI arguments parsing" in titles_a
    assert "Implement CLI arguments parsing" not in titles_b

    assert "Setup webhook listener" in titles_b
    assert "Setup webhook listener" not in titles_a


def test_project_directory_collision(temp_workspace):
    ps: ProjectService = temp_workspace["proj_service"]
    root: Path = temp_workspace["root"]

    parent_dir = root / "parent_project"
    ps.create_project(
        project_id="parent",
        name="Parent Project",
        root_path=str(parent_dir)
    )

    # Attempting to create a child project inside parent_dir must be rejected
    child_dir = parent_dir / "nested_subproject"
    with pytest.raises(ProjectCollisionError):
        ps.create_project(
            project_id="nested",
            name="Nested Subproject",
            root_path=str(child_dir)
        )
