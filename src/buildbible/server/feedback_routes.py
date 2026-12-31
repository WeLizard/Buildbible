"""Owner-only, local Studio view of the same scoped feedback stores used by MCP/CLI.

Not registered on the mobile-only server and deliberately absent from public_route policy.
"""
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..core.exceptions import ProjectNotFoundError
from ..storage.safe_io import validate_safe_id
from ..onboarding.feedback import FeedbackStore, Conflict, StorageUnavailable


class WriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(max_length=180)
    key: str = Field(max_length=120)
    payload: dict[str, Any]


def register_feedback_routes(app: FastAPI, project_service, state_dir: Path, task_service):
    def store(scope):
        if scope == "studio":
            return FeedbackStore.studio(state_dir)
        if not scope.startswith("project:"):
            raise HTTPException(422,"Choose an authorized feedback scope")
        pid=scope[len("project:"):]
        try:
            validate_safe_id(pid)
            project=project_service.get_project(pid)
            with project_service.project_store.db_manager.get_connection() as conn:
                registered=conn.execute("SELECT root_path FROM projects_index WHERE project_id=?",(pid,)).fetchone()
            if registered is None or Path(registered["root_path"]).resolve()!=Path(project.root_path).resolve():
                raise ValueError("Project registry mismatch")
            if project.id != pid or str(project.root_path).startswith(("\\\\","//")):
                raise ValueError("Project unavailable")
            result=FeedbackStore.project(project.root_path,"owner",owner=True)
            if result.scope != pid:
                raise ValueError("Project unavailable")
            return result
        except (ProjectNotFoundError, OSError, ValueError, KeyError) as exc:
            raise HTTPException(404,"Project feedback scope unavailable") from exc

    def scopes():
        rows=[{"key":"studio","name":"Студия","available":True,"supports_create":False}]
        for project in project_service.list_projects():
            if project.extensions.get("unreachable"):
                available=False
            else:
                try:
                    store("project:"+project.id)
                    available=True
                except HTTPException:
                    available=False
            rows.append({"key":"project:"+project.id,"name":project.name,"available":available,"supports_create":available})
        return rows

    def readback_target(pid):
        try:
            return store("project:"+pid)
        except HTTPException:
            return None

    def mutate(call):
        try:
            return call()
        except Conflict as exc:
            raise HTTPException(409,str(exc)) from exc
        except StorageUnavailable as exc:
            raise HTTPException(503,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc
        except OSError as exc:
            raise HTTPException(503,"Feedback storage unavailable; nothing confirmed") from exc

    @app.get("/api/feedback/scopes")
    def feedback_scopes():
        return {"scopes":scopes()}

    @app.get("/api/feedback/issues")
    def feedback_list(scope: str="all", status: str | None=None, category: str | None=None,
                      component: str | None=None, version: str | None=None, actor: str | None=None, confidence: str | None=None,
                      since: str | None=None, until: str | None=None, query: str="", limit: int=Query(50,ge=1,le=100),
                      offset: int=Query(0,ge=0,le=1000000)):
        filters=dict(status=status,category=category,component=component,version=version,actor=actor,confidence=confidence,since=since,until=until,query=query)
        if scope!="all":
            page=mutate(lambda: store(scope).list(limit=limit,offset=offset,**filters))
            return {**page,"issues":[{**i,"scope_key":scope} for i in page["issues"]],
                    "unavailable_scopes":[]}
        if offset>1000:
            raise HTTPException(422,"Narrow the global filter or select a project to browse more than 1000 cards")
        total=observed=0;counts={};rows=[];unavailable=[]
        for item in scopes():
            if not item["available"]:
                unavailable.append(item["key"])
                continue
            try:
                st=store(item["key"])
                page=st.list(limit=min(100,offset+limit),**filters)
                total+=page["total"];observed+=page["observations"]
                for key,count in page["counts"].items():
                    counts[key]=counts.get(key,0)+count
                collected=list(page["issues"])
                while len(collected)<min(page["total"],offset+limit):
                    nxt=st.list(limit=min(100,offset+limit-len(collected)),offset=len(collected),**filters)["issues"]
                    if not nxt:
                        break
                    collected.extend(nxt)
                rows.extend({**r,"scope_key":item["key"],"scope_name":item["name"]} for r in collected)
            except HTTPException:
                unavailable.append(item["key"])
            except (OSError, StorageUnavailable):
                unavailable.append(item["key"])
            except ValueError as exc:
                raise HTTPException(422,str(exc)) from exc
        rows.sort(key=lambda i:(i["last_seen"],i["id"]),reverse=True)
        return {"scope":"all","issues":rows[offset:offset+limit],"total":total,"counts":counts,
                "observations":observed,"unavailable_scopes":unavailable}

    @app.get("/api/feedback/recurrences")
    def feedback_recurrences(scope: str="all",min_observations: int=Query(2,ge=2,le=1000000),
                             limit: int=Query(20,ge=1,le=100),offset: int=Query(0,ge=0,le=1000000)):
        if scope!="all":
            page=mutate(lambda: store(scope).recurrences(min_observations=min_observations,limit=limit,offset=offset))
            return {**page,"groups":[{**g,"scope_key":scope} for g in page["groups"]],"unavailable_scopes":[]}
        if offset>1000:
            raise HTTPException(422,"Narrow the recurrence scope to browse more than the global overview limit")
        total=0;rows=[];unavailable=[]
        for item in scopes():
            if not item["available"]:
                unavailable.append(item["key"]);continue
            try:
                st=store(item["key"])
                page=st.recurrences(min_observations=min_observations,limit=min(100,offset+limit))
                total+=page["total"];collected=list(page["groups"])
                while len(collected)<min(page["total"],offset+limit):
                    nxt=st.recurrences(min_observations=min_observations,limit=min(100,offset+limit-len(collected)),offset=len(collected))["groups"]
                    if not nxt:break
                    collected.extend(nxt)
                rows.extend({**g,"scope_key":item["key"],"scope_name":item["name"]} for g in collected)
            except (OSError,StorageUnavailable,HTTPException):
                unavailable.append(item["key"])
            except ValueError as exc:
                raise HTTPException(422,str(exc)) from exc
        rows.sort(key=lambda g:(g["after_resolution_open_reproduced"]>0,g["open_issue_count"],g["linked_issue_count"],g["after_resolution_reproduced"]>0,g["actor_count"],g["observation_count"],g["last_seen"],g["fingerprint"]),reverse=True)
        return {"scope":"all","total":total,"groups":rows[offset:offset+limit],"unavailable_scopes":unavailable}

    @app.get("/api/feedback/summary")
    def feedback_summary(scope: str="all"):
        data=feedback_list(scope=scope,limit=1,offset=0)
        return {k:v for k,v in data.items() if k != "issues"}

    @app.get("/api/feedback/issues/{issue_id}")
    def feedback_get(issue_id: str, scope: str,
                     observation_limit: int=Query(25,ge=1,le=100), observation_offset: int=Query(0,ge=0),
                     history_limit: int=Query(50,ge=1,le=100), history_offset: int=Query(0,ge=0),
                     clarification_limit: int=Query(20,ge=1,le=100), clarification_offset: int=Query(0,ge=0),
                     proposal_limit: int=Query(25,ge=1,le=100),proposal_offset: int=Query(0,ge=0),proposal_id: str | None=None):
        try:
            return store(scope).get(issue_id,observation_limit=observation_limit,observation_offset=observation_offset,
                history_limit=history_limit,history_offset=history_offset,clarification_limit=clarification_limit,
                clarification_offset=clarification_offset,proposal_limit=proposal_limit,proposal_offset=proposal_offset,proposal_id=proposal_id,target_resolver=readback_target)
        except StorageUnavailable as exc:
            raise HTTPException(503,str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(404,"Issue not found in authorized feedback scope") from exc

    @app.post("/api/feedback/observations",status_code=201)
    def feedback_report(req: WriteRequest):
        return mutate(lambda: store(req.scope).report(req.key,req.payload))

    @app.post("/api/feedback/observations/{observation_id}/clarifications")
    def feedback_clarify(observation_id: str, req: WriteRequest):
        if set(req.payload)!={"text"}:
            raise HTTPException(422,"Clarification requires text only")
        return mutate(lambda: store(req.scope).clarify(observation_id,req.key,req.payload["text"]))

    @app.post("/api/feedback/issues/{issue_id}/decisions")
    def feedback_decide(issue_id: str, req: WriteRequest):
        return mutate(lambda: store(req.scope).decide(issue_id,req.key,req.payload))

    @app.get("/api/feedback/tasks")
    def feedback_tasks(scope: str,limit: int=Query(100,ge=1,le=100),offset: int=Query(0,ge=0)):
        return mutate(lambda: store(scope).task_candidates(limit,offset))

    @app.post("/api/feedback/issues/{issue_id}/analyses")
    def feedback_propose(issue_id: str,req: WriteRequest):
        return mutate(lambda: store(req.scope).propose(issue_id,req.key,req.payload))

    def destination(req):
        ident=req.payload.get("target_project_id")
        if not isinstance(ident,str):
            raise HTTPException(422,"Choose an explicit destination project")
        return store("project:"+ident)

    @app.post("/api/feedback/issues/{issue_id}/link")
    def feedback_link(issue_id: str,req: WriteRequest):
        return mutate(lambda: store(req.scope).link_task(issue_id,req.key,req.payload,destination(req)))

    @app.post("/api/feedback/issues/{issue_id}/create-task")
    def feedback_create_task(issue_id: str,req: WriteRequest):
        return mutate(lambda: store(req.scope).create_task(issue_id,req.key,req.payload,destination(req),native_create=task_service.create_task_once))


    def linked_target(st,issue_id):
        return store("project:"+st.linked_destination(issue_id))

    @app.post("/api/feedback/issues/{issue_id}/verify")
    def feedback_verify(issue_id: str,req: WriteRequest):
        def run():
            st=store(req.scope)
            return st.verify_resolution(issue_id,req.key,req.payload,linked_target(st,issue_id))
        return mutate(run)

    @app.post("/api/feedback/issues/{issue_id}/resolve")
    def feedback_resolve(issue_id: str,req: WriteRequest):
        def run():
            st=store(req.scope)
            return st.resolve(issue_id,req.key,req.payload,linked_target(st,issue_id))
        return mutate(run)

    @app.post("/api/feedback/issues/{issue_id}/reopen")
    def feedback_reopen(issue_id: str,req: WriteRequest):
        return mutate(lambda: store(req.scope).reopen_linked(issue_id,req.key,req.payload))
