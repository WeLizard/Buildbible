import pytest
from buildbible.core.models import Task, Stage, TaskStatus, Project, ProjectKind


def test_task_weighted_progress():
    stages = [
        Stage(stage_id="s1", title="Stage 1", weight=2.0, is_completed=True),
        Stage(stage_id="s2", title="Stage 2", weight=3.0, is_completed=False),
        Stage(stage_id="s3", title="Stage 3", weight=5.0, is_completed=False),
    ]
    task = Task(
        id="t1",
        project_id="p1",
        title="Complex Task",
        stages=stages
    )
    # 2.0 / (2+3+5) = 2 / 10 = 20%
    assert task.progress_percentage == 20.0

    stages[1].is_completed = True
    # (2+3) / 10 = 50%
    assert task.progress_percentage == 50.0

    stages[2].is_completed = True
    assert task.progress_percentage == 100.0


def test_task_without_stages():
    task = Task(id="t2", project_id="p1", title="Simple Task")
    assert task.progress_percentage == 0.0

    task.status = TaskStatus.DONE
    assert task.progress_percentage == 100.0


def test_project_model_creation():
    p = Project(
        id="sample",
        name="Sample Project",
        root_path="/tmp/sample",
        kind=ProjectKind.CODE
    )
    assert p.id == "sample"
    assert p.kind == ProjectKind.CODE
    assert len(p.sources) == 0
