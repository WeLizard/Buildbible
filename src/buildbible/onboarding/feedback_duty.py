'''Fail-closed seam for an isolated, bounded feedback-only duty launcher.

The existing duty tick/inbox owns scheduling and concurrency. The production
Worker has no verified review-only launcher yet: no model starts. Tests may
inject a trusted fake adapter; do not wire a normal full-project runner.
'''

from .feedback import FeedbackStore, Conflict, StorageUnavailable

KIND="feedback_review"
ACTOR="agent:feedback-review"
MAX_BATCH=20
LEASE_SECONDS=900
MAX_TURNS=12
MAX_SECONDS=840  # leave time to persist completion before lease expiry


class ReviewSession:
    '''Lease-bound operations for a future dedicated MCP adapter, not general tool access.'''
    def __init__(self,store,batch):
        self._store=store
        self.token=batch["token"]
        self.items=tuple(dict(row) for row in batch["issues"])
        self.expires_at=batch["expires_at"]

    def _active(self,issue_id):
        current=self._store.batch_status()
        row=next((x for x in current["issues"] if x["issue_id"]==issue_id),None)
        if current["token"]!=self.token or not row:
            raise Conflict("Feedback review lease changed; do not inspect or propose outside the reserved batch")
        return row

    def get(self,issue_id):
        self._active(issue_id)
        return self._store.get(issue_id)

    def propose(self,issue_id,key,payload):
        row=self._active(issue_id)
        if payload.get("expected_revision")!=row["revision"]:
            raise Conflict("Feedback review revision changed")
        if payload.get("batch_token",self.token)!=self.token:
            raise Conflict("Wrong feedback review token")
        return self._store.propose(issue_id,key,{**payload,"batch_token":self.token})


def status(companion,s,data=None):
    '''Owner UI must not imply a usable production launcher is configured.'''
    from . import duty
    data=data if data is not None else duty._inbox(companion)
    return {"configured":bool(s.get("feedback_review_daily")),"available":False,
            "hour":s.get("feedback_review_hour",9),"status":"adapter_unavailable" if s.get("feedback_review_daily") else "off",
            "last":data.get("feedback_review")}


def _finish(companion,event,now,status_name):
    '''Release only this analysis lease, never ordinary work. No same-day retries.'''
    from . import duty
    try:
        st=FeedbackStore.project(companion,ACTOR)
        accepted=0
        for item in event.get("review_issues",[]):
            p=st.get(item["issue_id"]).get("latest_proposal")
            if p and p["actor_id"]==ACTOR and p["issue_revision"]==item["revision"]+1:
                accepted+=1
        st.release_batch("duty-release:"+event["id"],event["review_token"])
        total=len(event.get("review_issues",[]))
        event["review_proposals"]=accepted
        success=status_name=="finished" and accepted==total
        outcome="review_complete" if success else "review_cancelled" if status_name=="cancelled" else "review_incomplete"
        duty._close(event,"done" if success or status_name=="cancelled" else "failed",now,outcome,
                    f"Предложений: {accepted} из {total}. Неразобранные сообщения остаются в Курилке.")
    except (OSError,ValueError):
        duty._close(event,"failed",now,"review_incomplete","Не удалось подтвердить разбор. Lease истечёт; сообщения сохранены.")


def start_due(companion,s,now,claim,start,busy):
    '''Called only from existing duty.tick after ordinary event selection is empty.

    Persist same-day reservation before invoking a trusted dedicated launcher.
    No adapter, disabled configuration, empty queue or ordinary waiting work:
    no model invocation. A lost launch response cannot cause another same-day run.
    '''
    from . import duty
    if not s.get("feedback_review_daily"):
        return {"feedback_review":"off"}
    if start is None:
        return {"feedback_review":"adapter_unavailable"}
    if not s.get("enabled") or s.get("worker")!="studio" or s.get("paused") or not s.get("runner"):
        return {"feedback_review":"disabled"}
    if now.astimezone().hour<s.get("feedback_review_hour",9):
        return {"feedback_review":"not_due"}
    day=duty._local_day(now)
    st=FeedbackStore.project(companion,ACTOR)
    with duty._lock(companion):
        # Re-read owner options under the same lock as ordinary duty claims.
        s=duty.settings(companion)
        if not s.get("feedback_review_daily") or not s["enabled"] or s["worker"]!="studio" or s["paused"] or not s["runner"]:
            return {"feedback_review":"disabled"}
        if now.astimezone().hour<s.get("feedback_review_hour",9):
            return {"feedback_review":"not_due"}
        data=duty._inbox(companion)
        if data.get("feedback_review",{}).get("day")==day:
            return {"feedback_review":"already_checked"}
        if data["runs"].get(day,0)>=s["max_runs_per_day"]:
            return {"feedback_review":"daily_limit"}
        if busy(companion) or any(e["status"] in ("pending","taken") for e in data["events"]):
            return {"feedback_review":"ordinary_work_waiting"}
        if not st.path.exists() and not st.path.is_symlink():
            batch={"token":None,"issues":[]}
        else:
            try:
                if not st.path.is_file():
                    raise StorageUnavailable("Feedback path unavailable")
                batch=st.take_batch("duty-review:"+day,limit=MAX_BATCH,lease_seconds=LEASE_SECONDS)
            except Conflict:
                return {"feedback_review":"lease_busy"}
            except (OSError,ValueError):
                data["feedback_review"]={"day":day,"status":"unavailable","count":0}
                duty._save_inbox(companion,data)
                return {"feedback_review":"unavailable"}
        if not batch["issues"]:
            data["feedback_review"]={"day":day,"status":"empty","count":0}
            duty._save_inbox(companion,data)
            return {"feedback_review":"empty"}
        # Receipt might survive a crash before the duty marker. An expired/
        # emptied receipt must not launch after restart; next day can take fresh work.
        current=st.batch_status()
        if current["token"]!=batch["token"] or not current["issues"]:
            st.release_batch("duty-expired:"+day,batch["token"])
            data["feedback_review"]={"day":day,"status":"expired","count":0}
            duty._save_inbox(companion,data)
            return {"feedback_review":"expired"}
        batch=current
        event=duty._post_locked(data,"timer","Курилка: отдельный анализ не более 20 карточек",KIND,now,
                                "feedback-review:"+day,None,None,None)
        event.update(status="taken",taken_by=claim,taken_at=duty._iso(now),allow_edits=False,
                     review_token=batch["token"],review_issues=batch["issues"])
        data["feedback_review"]={"day":day,"status":"reserved","event_id":event["id"],"count":len(batch["issues"])}
        data["runs"]={day:data["runs"].get(day,0)+1}
        duty._save_inbox(companion,data)
    def close_failed(message):
        with duty._lock(companion):
            data=duty._inbox(companion)
            item=next(e for e in data["events"] if e["id"]==event["id"])
            _finish(companion,item,now,"failed")
            data["feedback_review"].update(status="failed",reason=message)
            duty._save_inbox(companion,data)
        return {"feedback_review":"failed"}
    # A configured review may be switched off before the adapter starts.
    fresh=duty.settings(companion)
    if not duty.master_on() or not fresh.get("feedback_review_daily") or not fresh["enabled"] or fresh["worker"]!="studio" or fresh["paused"] or fresh["runner"]!=s["runner"]:
        return close_failed("Owner configuration changed before launch")
    try:
        from datetime import datetime
        from .feedback import _analysis_now
        current=st.batch_status()
        remaining=int((datetime.fromisoformat(batch["expires_at"])-_analysis_now()).total_seconds())
        if current["token"]!=batch["token"] or not current["issues"] or remaining<30:
            return close_failed("Review lease no longer has sufficient time")
        run=start(companion,s["runner"],ReviewSession(st,current),allow_edits=False,profile="feedback-review",
                  max_seconds=min(MAX_SECONDS,remaining-15),max_turns=MAX_TURNS)
        from .runs import RUN_ID
        if not isinstance(run,dict) or not RUN_ID.fullmatch(str(run.get("id",""))):
            raise ValueError("Dedicated launcher returned no run ID")
    except Exception:
        return close_failed("Dedicated launcher did not confirm the start")
    with duty._lock(companion):
        data=duty._inbox(companion)
        item=next(e for e in data["events"] if e["id"]==event["id"])
        item["taken_by"]="run:"+run["id"]
        data["feedback_review"].update(status="started",run_id=run["id"])
        duty._save_inbox(companion,data)
    return {"feedback_review":"started","started":run["id"]}
