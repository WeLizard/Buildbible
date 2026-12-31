"""Independent native queue replay across separate local processes."""
import os
import subprocess
import sys
from pathlib import Path
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.project_service import ProjectService
from buildbible.services.task_service import TaskService
from buildbible.storage.tasks_store import TasksStore


def test_native_reserved_create_once_across_processes(tmp_path,monkeypatch):
    home=tmp_path/"synthetic-home";home.mkdir()
    monkeypatch.setenv("USERPROFILE",str(home))
    monkeypatch.setenv("HOME",str(home))
    db=tmp_path/"db.sqlite";root=tmp_path/"native";pid="native-pilot"
    projects=ProjectStore(DatabaseManager(db))
    ProjectService(projects).create_project(pid,"Synthetic native pilot",str(root))
    service=TaskService(projects)
    service.create_task(pid,"Original work")
    before=[t.id for t in service.list_tasks(pid)]
    stable="fb-0123456789abcdef01234567"
    code="""import sys
from pathlib import Path
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.services.task_service import TaskService
db,pid,root,ident=sys.argv[1:]
task=TaskService(ProjectStore(DatabaseManager(db))).create_task_once(pid,ident,"Reserved proposal","One task only","Feedback test",expected_root=Path(root))
print(task.id)
"""
    env={**os.environ,"PYTHONPATH":str(Path(__file__).resolve().parents[1]/"src")}
    procs=[subprocess.Popen([sys.executable,"-B","-c",code,str(db),pid,str(root),stable],
                           env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8")
           for _ in range(4)]
    outputs=[p.communicate(timeout=30) for p in procs]
    assert all(p.returncode==0 for p in procs),outputs
    assert [out.strip() for out,_ in outputs]==[stable]*4
    assert [t.id for t in TasksStore(root).load_tasks(pid)]==before+[stable]
    assert (root/"TASKS.md").read_text(encoding="utf-8").count("<!-- id:"+stable+" -->")==1
    assert not list((root/".buildbible"/"tasks").glob("*.conflict.*"))
