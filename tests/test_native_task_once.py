"""Owner-approved native task creation: durable ID, normal queue, no overwrite."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from buildbible.core.exceptions import TaskConflictError
from buildbible.core.models import Task,TaskStatus,Stage,Actor,ActorRole
from buildbible.storage.tasks_store import TasksStore
from test_tasks import task_fixture  # noqa: F401


ID="task-feedback-0123456789abcdef0123456789abcdef"
TITLE="Fix the owner-approved problem"
CRITERIA="The exact regression passes"
INTENT="Feedback proposal revision 2"


def fixture(data):
    ts=data["task_service"]; pid=data["project_id"]
    store=ts._get_store(pid)
    return ts,pid,store


def create(ts,pid,**kw):
    return ts.create_task_once(pid,ID,kw.get("title",TITLE),kw.get("criteria",CRITERIA),kw.get("intent",INTENT))


def test_native_task_once_appends_at_end_and_retries(task_fixture):
    ts,pid,store=fixture(task_fixture)
    baseline=[t.id for t in ts.list_tasks(pid)]
    a=ts.create_task(pid,"Existing first");b=ts.create_task(pid,"Existing second")
    first=create(ts,pid);second=create(ts,pid)
    assert first.id==second.id==ID
    assert [t.id for t in ts.list_tasks(pid)]==baseline+[a.id,b.id,ID]
    md=(store.project_root/"TASKS.md").read_text(encoding="utf-8")
    assert md.count("<!-- id:"+ID+" -->")==1
    assert (store.project_root/".buildbible"/"tasks"/(ID+".json")).is_file()
    assert second.intent==INTENT and second.acceptance_criteria==CRITERIA
    assert second.status==TaskStatus.BACKLOG and not second.assigned_actor_id


def test_native_task_once_concurrent_same_key(task_fixture):
    ts,pid,store=fixture(task_fixture)
    baseline=[t.id for t in ts.list_tasks(pid)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows=list(pool.map(lambda _:create(ts,pid),range(10)))
    assert all(t.id==ID for t in rows)
    assert [t.id for t in ts.list_tasks(pid)]==baseline+[ID]
    assert (store.project_root/"TASKS.md").read_text(encoding="utf-8").count("<!-- id:"+ID+" -->")==1
    assert not list((store.project_root/".buildbible"/"tasks").glob("*.conflict.*"))


def test_native_task_once_conflicting_payload_refused(task_fixture):
    ts,pid,store=fixture(task_fixture)
    create(ts,pid)
    md=store.project_root/"TASKS.md";before=md.read_bytes()
    with pytest.raises(TaskConflictError):
        create(ts,pid,title="Another proposal")
    assert md.read_bytes()==before


def test_native_task_once_crash_after_markdown_and_before_json(task_fixture,monkeypatch):
    ts,pid,store=fixture(task_fixture)
    baseline=[t.id for t in ts.list_tasks(pid)]
    a=ts.create_task(pid,"Existing task")
    original=TasksStore._create_initial_json_once
    def crash(*args,**kwargs):
        raise RuntimeError("Simulated lost process after Markdown")
    monkeypatch.setattr(TasksStore,"_create_initial_json_once",crash)
    with pytest.raises(RuntimeError):
        create(ts,pid)
    md=store.project_root/"TASKS.md"
    assert md.read_text(encoding="utf-8").count("<!-- id:"+ID+" -->")==1
    assert not (store.project_root/".buildbible"/"tasks"/(ID+".json")).exists()
    monkeypatch.setattr(TasksStore,"_create_initial_json_once",original)
    result=create(ts,pid)
    assert [t.id for t in ts.list_tasks(pid)]==baseline+[a.id,ID]
    assert result.intent==INTENT
    assert md.read_text(encoding="utf-8").count("<!-- id:"+ID+" -->")==1


def test_native_task_once_retry_preserves_owner_changes(task_fixture):
    ts,pid,store=fixture(task_fixture)
    baseline=[t.id for t in ts.list_tasks(pid)]
    task=create(ts,pid)
    task.title="Owner renamed the task after creation"
    task.status=TaskStatus.IN_PROGRESS
    task.stages=[Stage(stage_id="actual",title="Owner stage")]
    task.notes=[{"text":"Owner work"}]
    store.save_task_json(task)
    path=store.project_root/".buildbible"/"tasks"/(ID+".json"); before=path.read_bytes()
    retry=create(ts,pid)
    assert retry.title==task.title and retry.status==TaskStatus.IN_PROGRESS
    assert retry.stages[0].stage_id=="actual" and retry.notes==task.notes
    assert path.read_bytes()==before
    assert [t.id for t in ts.list_tasks(pid)]==baseline+[ID]


def test_native_task_once_preserves_valid_markdown_and_no_task_injection(task_fixture):
    ts,pid,store=fixture(task_fixture)
    baseline=[t.id for t in ts.list_tasks(pid)]
    text="First check\n- [ ] **Injected task.** <!-- id:foreign -->"
    task=create(ts,pid,title="Verify **visual** result",criteria=text)
    assert task.acceptance_criteria==text and task.title=="Verify **visual** result"
    assert [t.id for t in ts.list_tasks(pid)]==baseline+[ID]
    md=(store.project_root/"TASKS.md").read_text(encoding="utf-8")
    assert md.count("<!-- id:"+ID+" -->")==1
    assert "<!-- id:foreign -->" not in md
    assert [t.id for t in store.load_tasks_from_markdown(project_id=pid)]==baseline+[ID]


def test_native_task_once_refuses_unrelated_existing_id(task_fixture):
    ts,pid,store=fixture(task_fixture)
    existing=Task(id=ID,project_id=pid,title="Unrelated task")
    store.append_task_to_markdown(existing);store.save_task_json(existing)
    before=(store.project_root/"TASKS.md").read_bytes()
    with pytest.raises(TaskConflictError):
        create(ts,pid)
    assert (store.project_root/"TASKS.md").read_bytes()==before


def test_native_task_once_does_not_restore_deliberately_deleted_task(task_fixture):
    ts,pid,store=fixture(task_fixture)
    create(ts,pid)
    md=store.project_root/"TASKS.md"
    md.write_text("# TASKS\n",encoding="utf-8")
    (store.project_root/".buildbible"/"tasks"/(ID+".json")).unlink()
    with pytest.raises(TaskConflictError):
        create(ts,pid)
    assert ID not in md.read_text(encoding="utf-8")
    assert not (store.project_root/".buildbible"/"tasks"/(ID+".json")).exists()


def test_native_task_once_rejects_relocated_registry_target(task_fixture,tmp_path):
    ts,pid,store=fixture(task_fixture)
    other=tmp_path/"other"
    other.mkdir()
    with pytest.raises(TaskConflictError):
        ts.create_task_once(pid,ID,TITLE,CRITERIA,INTENT,expected_root=other)
    assert not list((store.project_root/".buildbible"/"tasks").glob(ID+".json"))
    assert not (other/"TASKS.md").exists()
    assert ts.create_task_once(pid,ID,TITLE,CRITERIA,INTENT,expected_root=store.project_root).id==ID


def test_native_task_once_crash_then_changed_markdown_fails_closed(task_fixture,monkeypatch):
    ts,pid,store=fixture(task_fixture)
    original=TasksStore._create_initial_json_once
    def crash(*args,**kwargs):
        raise RuntimeError("Simulated interruption")
    monkeypatch.setattr(TasksStore,"_create_initial_json_once",crash)
    with pytest.raises(RuntimeError):
        create(ts,pid)
    md=store.project_root/"TASKS.md"
    md.write_text(md.read_text(encoding="utf-8").replace(TITLE,"Owner edited the row"),encoding="utf-8")
    before=md.read_bytes()
    monkeypatch.setattr(TasksStore,"_create_initial_json_once",original)
    with pytest.raises(TaskConflictError):
        create(ts,pid)
    assert md.read_bytes()==before
    assert not (store.project_root/".buildbible"/"tasks"/(ID+".json")).exists()


def test_native_task_once_corrupt_receipt_is_not_recreated(task_fixture):
    ts,pid,store=fixture(task_fixture)
    create(ts,pid)
    receipt=store.project_root/".buildbible"/"task-create-once"/(ID+".json")
    receipt.write_text("{",encoding="utf-8")
    before=(store.project_root/"TASKS.md").read_bytes()
    with pytest.raises(TaskConflictError):
        create(ts,pid)
    assert (store.project_root/"TASKS.md").read_bytes()==before
    assert receipt.read_text(encoding="utf-8")=="{"


def test_native_task_once_registry_moves_before_writer_lock(task_fixture,tmp_path,monkeypatch):
    ts,pid,store=fixture(task_fixture)
    original=ts.project_store.get_project
    registered=original(pid)
    other=tmp_path/"relocated"
    other.mkdir()
    calls=0
    def moving(project_id):
        nonlocal calls
        calls+=1
        return registered if calls==1 else registered.model_copy(update={"root_path":str(other)})
    monkeypatch.setattr(ts.project_store,"get_project",moving)
    before=(store.project_root/"TASKS.md").read_bytes()
    with pytest.raises(TaskConflictError):
        ts.create_task_once(pid,ID,TITLE,CRITERIA,INTENT,expected_root=store.project_root)
    assert (store.project_root/"TASKS.md").read_bytes()==before
    assert not (other/"TASKS.md").exists()
    assert not (store.project_root/".buildbible"/"task-create-once"/(ID+".json")).exists()


@pytest.mark.parametrize("bad_id",["bad:stream","CON","LPT3","trailing.","ordinary\n","x"*120])
def test_native_task_once_rejects_ambiguous_windows_file_ids_before_store(task_fixture,monkeypatch,bad_id):
    ts,pid,store=fixture(task_fixture)
    def forbidden(*args,**kwargs):
        raise AssertionError("Invalid native ID reached filesystem writer")
    monkeypatch.setattr(TasksStore,"create_task_once",forbidden)
    with pytest.raises(ValueError):
        ts.create_task_once(pid,bad_id,TITLE,CRITERIA,INTENT)
