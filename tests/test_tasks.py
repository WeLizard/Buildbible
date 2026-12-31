import pytest
from buildbible.core.models import Stage, TaskStatus, Actor, ActorRole
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService


@pytest.fixture
def task_fixture(tmp_path):
    db_path = tmp_path / "test_tasks_db.sqlite"
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)
    task_service = TaskService(proj_store)

    proj_dir = tmp_path / "proj"
    proj_service.create_project(
        project_id="p1",
        name="Task Test Project",
        root_path=str(proj_dir)
    )

    return {
        "task_service": task_service,
        "project_id": "p1"
    }


def test_task_stages_and_agent_permission(task_fixture):
    ts: TaskService = task_fixture["task_service"]
    pid = task_fixture["project_id"]

    stages = [
        Stage(stage_id="s1", title="Write Code", weight=1.0),
        Stage(stage_id="s2", title="Write Tests", weight=1.0)
    ]

    task = ts.create_task(
        project_id=pid,
        title="Feature with Stages",
        acceptance_criteria="All passing",
        stages=stages
    )
    assert task.progress_percentage == 0.0

    # Agent updates stage 1
    agent = Actor(id="claude_agent", role=ActorRole.AGENT, session_id="s123")
    t1 = ts.update_stage(
        project_id=pid,
        task_id=task.id,
        stage_id="s1",
        is_completed=True,
        evidence_summary="Code in src/main.py",
        actor=agent
    )
    assert t1.progress_percentage == 50.0

    # Agent attempts to mark task as DONE directly
    t2 = ts.update_task_status(
        project_id=pid,
        task_id=task.id,
        new_status=TaskStatus.DONE,
        actor=agent
    )
    # Per PLAN.md: Agent cannot unilaterally close task without owner acceptance -> moves to REVIEW
    assert t2.status == TaskStatus.REVIEW

    # Owner reviews and accepts as DONE
    owner = Actor(id="owner_user", role=ActorRole.OWNER, session_id="s_owner")
    t3 = ts.update_task_status(
        project_id=pid,
        task_id=task.id,
        new_status=TaskStatus.DONE,
        actor=owner
    )
    assert t3.status == TaskStatus.DONE
