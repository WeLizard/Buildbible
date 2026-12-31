"""Owner-only bridge from a feedback task decision to the EXISTING task stores.

No task is manufactured by an agent. Connected task creation appends one
ordinary owner create event with an immutable ID under the journal lock.
"""
from pathlib import Path

from . import changes as ch
from .queue_identity import queue_view
from .work import owner_tasks, work_state
from ..storage.tasks_store import TasksStore


def _connected_tasks(companion, events):
    raw=ch.canonical_queue(companion,include_closed=True)
    if (raw or {}).get("unreadable"):
        raise ValueError("Task queue unavailable; do not infer missing tasks")
    view=queue_view(companion,raw,events) or {}
    states=work_state(events)
    rows=[]
    for row in view.get("items",[])+view.get("closed",[]):
        if row.get("identity_requires_owner"):
            continue
        r={"id":row["id"],"title":row["title"],"status":row.get("status","unknown"),
           "aliases":row.get("queue_aliases",[])}
        st=states.get(r["id"],{})
        if st.get("claim"):
            r["status"]=st["claim"]["status"]
        rows.append(r)
    present={r["id"] for r in rows}
    for owner in owner_tasks(events):
        if owner["id"] not in present:
            state=states.get(owner["id"],{})
            rows.append({"id":owner["id"],"title":owner["text"],"status":(state.get("claim") or {}).get("status","open"),"aliases":[]})
    return rows, raw


def task_rows(target):
    if target.scope is None:
        raise ValueError("Choose a registered destination project")
    if target.companion:
        errors=[];events=ch.read_events(target.companion,errors)
        if errors:
            raise ValueError("Task journal damaged; do not create or link")
        return _connected_tasks(target.companion,events)[0]
    return [{"id":t.id,"title":t.title,"status":t.status.value,"aliases":[]}
            for t in TasksStore(str(target.root)).load_tasks(target.scope)]


def find_task(target, task_id):
    ch._check_name("task",task_id,ch.TASK_ID)
    row=next((r for r in task_rows(target) if task_id==r["id"] or task_id in r.get("aliases",[])),None)
    if row is None:
        raise ValueError("Task does not exist in this destination")
    return row


def append_reserved(target, intent):
    """Retry-safe owner event: no writes to the product or its Markdown queue."""
    if target.companion is None:
        raise ValueError("Safe native task creation is not supported; link an existing task")
    companion=Path(target.companion)
    with ch._journal_lock(companion):
        errors=[];events=ch.read_events(companion,errors)
        if errors:
            raise ValueError("Task journal damaged; resumption needs owner reconciliation")
        matches=[e for e in events if e.get("id")==intent["event_id"] or
                 (e.get("kind")=="create" and e.get("target")==intent["task_id"])]
        expected={"id":intent["event_id"],"by":"owner","kind":"create","target":intent["task_id"],
                  "text":intent["task_text"],"feedback_issue_id":intent["issue_id"],
                  "feedback_proposal_id":intent["proposal_id"]}
        if matches:
            if len(matches)==1 and all(matches[0].get(k)==v for k,v in expected.items()):
                return matches[0]
            raise ValueError("Reserved task ID conflicts with existing history; reconcile, never duplicate")
        rows,raw=_connected_tasks(companion,events)
        raw=raw or {}
        if any(r["id"]==intent["task_id"] or intent["task_id"] in r.get("aliases",[]) for r in rows) or any(
                r.get("id")==intent["task_id"] for r in raw.get("items",[])+raw.get("closed",[])):
            raise ValueError("Reserved task already exists in the source queue; reconcile")
        if any(e.get("target")==intent["task_id"] for e in events):
            raise ValueError("Reserved task ID already has unrelated history; reconcile")
        event={**expected,"at":ch._now()}
        ch._append_locked(companion,event)
        return event



def task_proof(target, task_id):
    '''Derive current ordinary acceptance. No task/feedback writes or inferred check pass.'''
    import hashlib,json
    def seal(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if target.companion:
        errors=[];events=ch.read_events(target.companion,errors)
        if errors:
            raise ValueError("Ordinary task journal unavailable")
        rows,_=_connected_tasks(target.companion,events)
        row=next((r for r in rows if r["id"]==task_id),None)
        if not row:
            raise ValueError("Linked task identity no longer current")
        state=work_state(events).get(task_id,{})
        claim=state.get("claim") or {};result=state.get("result") or {};decision=state.get("decision") or {}
        if ch.read_events(target.companion,errors)!=events or errors:
            raise ValueError("Ordinary task changed during proof read")
        p={"kind":"connected","status":row["status"],"accepted":False,"token":None,"evidence_ids":[],"verdict":state.get("verdict","none")}
        if claim.get("status")!="accepted" or decision.get("kind")!="accept" or not result.get("id"):
            return p
        event=next((e for e in reversed(events) if e.get("kind")=="accept" and e.get("by")=="owner" and e.get("target")==task_id
                    and e.get("ref")==result["id"] and e.get("at")==decision.get("at") and e.get("text")==decision.get("text")),None)
        if not event:
            return p
        submitted=set(result.get("covered_evidence_ids") or [])
        before=set()
        for e in events:
            if e.get("id")==result["id"]:
                break
            if e.get("target")==task_id and e.get("kind")=="evidence" and e.get("evidence"):
                before.add(e["evidence"])
        ids=[]
        for ev in state.get("evidence",[]):
            if ev["id"] not in before or ev.get("claim_id")!=result.get("claim_id"):
                continue
            if ev.get("evidence_kind")=="manual" or ev["id"] in submitted or (
                    "covered_evidence_ids" not in result and ev.get("state")==result.get("state")):
                ids.append(ev["id"])
        p.update(accepted=True,result_id=result["id"],decision_id=event["id"],evidence_ids=ids[-100:])
        p["token"]=seal([p,result.get("state"),claim.get("claim_id")])
        return p
    from .feedback import _guard_path
    from ..core.models import Task
    TasksStore.validate_create_once_id(task_id)
    path=target.root/".buildbible"/"tasks"/(task_id+".json")
    _guard_path(target.root,path)
    task=next((t for t in TasksStore(target.root).load_tasks(target.scope) if t.id==task_id),None)
    if task is None or task.project_id!=target.scope:
        raise ValueError("Linked native task unavailable")
    p={"kind":"native","status":task.status.value,"accepted":False,"token":None,"evidence_ids":[],"verdict":"not_accepted"}
    if task.status.value!="done" or not path.is_file():
        return p
    data=path.read_bytes()
    exact=Task.model_validate_json(data)
    if exact.id!=task.id or exact.project_id!=target.scope or exact.status.value!="done" or exact.model_dump()!=task.model_dump():
        raise ValueError("Native task changed during proof read")
    p.update(accepted=True,revision=task.block_sha256,evidence_ids=[s.stage_id for s in task.stages if s.is_completed and s.evidence_summary],
             verdict="owner_accepted")
    p["token"]=seal([p,hashlib.sha256(data).hexdigest()])
    return p
