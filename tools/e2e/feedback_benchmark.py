"""Bounded local feedback service benchmark; temporary synthetic data, no LLM/network.

By hand: it measures the time on the computer it runs on and passes no judgement.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.feedback import FeedbackStore, _json


def stats(values):
    xs=sorted(values)
    return {"n":len(xs),"p50_ms":round(statistics.median(xs)*1000,3),
            "p95_ms":round(xs[max(0,math.ceil(.95*len(xs))-1)]*1000,3),
            "max_ms":round(xs[-1]*1000,3)}


def main():
    with tempfile.TemporaryDirectory(prefix="bb-feedback-benchmark-") as temp:
        root=Path(temp);product=root/"product";product.mkdir()
        (product/"TASKS.md").write_text("- [ ] **T1 Existing task.**\n",encoding="utf-8")
        (product/"AGENTS.md").write_text("Queue: TASKS.md.\n",encoding="utf-8")
        before={p.name:p.read_bytes() for p in product.iterdir()}
        companion=root/"companion"
        adopt_project(product,companion,project_id="feedback-bench",name="Synthetic feedback benchmark",db_path=root/"bb.db")
        store=FeedbackStore.project(companion,"agent:bench-agent")
        # Seed the intended shape in one transaction. This is intentionally
        # NOT a timing measurement of five thousand real report operations.
        stamp="2026-01-01T00:00:00+00:00"
        seed_start=time.perf_counter()
        with store._connect(True) as conn:
            for i in range(1000):
                issue=f"fi-bench-{i:04d}";category="ux" if i%2==0 else "bug"
                status="NEW" if i%4!=3 else "TRIAGE";title=f"Ошибка синтетическая {i}"
                fp=hashlib.sha256(issue.encode()).hexdigest()
                conn.execute("INSERT INTO issues(id,title,category,component_id,version,impact,fingerprint,status,first_seen,last_seen,revision,duplicate_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)",
                             (issue,title,category,"synthetic-bridge","1","minor",fp,status,stamp,stamp,1))
                for j in range(5):
                    obs=f"fo-bench-{i:04d}-{j}";actor="agent:bench-seed"
                    payload={"category":category,"title":title,"actual":"Synthetic observation "+str(j),
                             "component_id":"synthetic-bridge","version":"1","impact":"minor","evidence_refs":[]}
                    canonical=_json(payload);digest=hashlib.sha256(canonical.encode()).hexdigest()
                    conn.execute("INSERT INTO observations(id,original_issue_id,actor_id,created_at,payload,fingerprint) VALUES(?,?,?,?,?,?)",
                                 (obs,issue,actor,stamp,canonical,fp))
                    conn.execute("INSERT INTO memberships VALUES(?,?)",(obs,issue))
                    conn.execute("INSERT INTO audit(id,issue_id,action,actor_id,created_at,payload) VALUES(?,?,?,?,?,?)",
                                 ("fe-"+obs,issue,"report",actor,stamp,_json({"observation_id":obs})))
                    answer={"issue_id":issue,"observation_id":obs,"received_at":stamp,"revision":1,"scope":"feedback-bench"}
                    conn.execute("INSERT INTO receipts VALUES(?,?,?,?,?)",(actor,"report","seed-"+obs,digest,_json(answer)))
        seed_seconds=time.perf_counter()-seed_start
        initial=store.list(limit=1)
        assert initial["total"]==1000 and initial["observations"]==5000
        # Warm the read path; then measure real durable reports and a filtered
        # first page at the representative size, including current SQLite IO.
        def page():
            return store.list(status="NEW",category="ux",query="ошибка",actor="agent:bench-seed",limit=50)
        for _ in range(5):
            assert len(page()["issues"])==50
        reads=[];writes=[]
        for i in range(100):
            start=time.perf_counter()
            out=store.report(f"measurement-{i}",{"category":"bug","title":f"Measured report {i}","actual":"Synthetic feedback measurement","impact":"minor"})
            writes.append(time.perf_counter()-start)
            assert out["observation_id"]
            if i%2==0:
                start=time.perf_counter();page_rows=page();reads.append(time.perf_counter()-start)
                assert len(page_rows["issues"])==50
        recurrence_reads=[]
        for _ in range(50):
            start=time.perf_counter(); result=store.recurrences(limit=20); recurrence_reads.append(time.perf_counter()-start)
            assert result["total"]==1000 and len(result["groups"])==20
        end=store.list(limit=1)
        assert end["total"]==1100 and end["observations"]==5100
        assert {p.name:p.read_bytes() for p in product.iterdir()}==before
        results={"method":"Local synchronous FeedbackStore durable report / SQLite filtered first page. Seed in transaction, warm reads, measured unique writes, no external model or HTTP; normal concurrent PC load.",
                 "initial_issues":1000,"initial_observations":5000,"final_issues":end["total"],"final_observations":end["observations"],
                 "seed_seconds":round(seed_seconds,3),"submit":stats(writes),"filtered_first_page":stats(reads),"recurrences_first_page":stats(recurrence_reads),
                 "cpu_logical":os.cpu_count(),"platform":platform.platform(),"temp_drive":root.drive,
                 "product_unchanged":True}
        results["target_submit_p95_lt_300ms"]=results["submit"]["p95_ms"]<300
        results["target_first_page_p95_lt_500ms"]=results["filtered_first_page"]["p95_ms"]<500
        results["target_recurrences_p95_lt_500ms"]=results["recurrences_first_page"]["p95_ms"]<500
        rendered=json.dumps(results,ensure_ascii=False,indent=2)
        out=os.environ.get("BB_FEEDBACK_BENCH_OUTPUT")
        if out:Path(out).write_text(rendered+"\n",encoding="utf-8")
        print(rendered)


if __name__=="__main__":
    main()
