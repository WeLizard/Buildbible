"""Local feedback inbox, independent of work allocation and executable operations.

One store per authorized project on its owner PC, or studio scope in local state.
All mutation receipts, facts, membership changes and audit records commit together.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
import uuid

from ..storage.safe_io import validate_safe_id, is_inside

CATEGORIES = ("bug", "instability", "ux", "automation", "tool", "documentation", "integration", "performance", "idea")
IMPACTS = ("blocker", "slowdown", "minor", "suggestion", "unknown")
CORRECTION_TARGETS = ("tool", "skill", "project_rule", "harness", "workflow", "docs", "canonical_source")
EVIDENCE_CONFIDENCES = ("unknown", "fact", "reproduction")
# In the words of the screen (web/feedback.js): the owner reads the task too, not only the agent that takes it.
TARGET_WORDS = {"tool": "инструмент", "skill": "навык агента", "project_rule": "правило проекта",
                "harness": "программа, в которой работает агент", "workflow": "порядок работы", "docs": "документ",
                "canonical_source": "главный источник сведений"}
CONFIDENCE_WORDS = {"fact": "есть факты", "reproduction": "удалось повторить"}
SUCCESS_WORDS = {"absent": "помехи больше нет", "reduced_or_absent": "помехи нет или она стала меньше"}
STATUSES = ("NEW", "TRIAGE", "NEEDS_INFO", "PROPOSED", "OWNER_REVIEW", "APPROVED", "DEFERRED", "REJECTED",
            "LINKED", "VERIFIED", "RESOLVED", "EXTERNAL", "DUPLICATE", "REOPENED")
SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issues (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, component_id TEXT,
 version TEXT, impact TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL,
 first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, revision INTEGER NOT NULL,
 duplicate_of TEXT REFERENCES issues(id)
);
CREATE TABLE IF NOT EXISTS observations (
 id TEXT PRIMARY KEY, original_issue_id TEXT NOT NULL REFERENCES issues(id),
 actor_id TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memberships (
 observation_id TEXT PRIMARY KEY REFERENCES observations(id), issue_id TEXT NOT NULL REFERENCES issues(id)
);
CREATE TABLE IF NOT EXISTS clarifications (
 id TEXT PRIMARY KEY, observation_id TEXT NOT NULL REFERENCES observations(id),
 actor_id TEXT NOT NULL, created_at TEXT NOT NULL, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, issue_id TEXT NOT NULL REFERENCES issues(id),
 related_issue_id TEXT REFERENCES issues(id), action TEXT NOT NULL, actor_id TEXT NOT NULL,
 created_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
 actor_id TEXT NOT NULL, operation TEXT NOT NULL, request_key TEXT NOT NULL,
 digest TEXT NOT NULL, answer TEXT NOT NULL, PRIMARY KEY(actor_id, operation, request_key)
);
CREATE TABLE IF NOT EXISTS proposals (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, issue_id TEXT NOT NULL REFERENCES issues(id),
 revision INTEGER NOT NULL, issue_revision INTEGER NOT NULL, actor_id TEXT NOT NULL, created_at TEXT NOT NULL,
 payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
 issue_id TEXT PRIMARY KEY REFERENCES issues(id), proposal_id TEXT NOT NULL REFERENCES proposals(id),
 issue_revision INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_links (
 issue_id TEXT PRIMARY KEY REFERENCES issues(id), project_id TEXT NOT NULL, target_root TEXT NOT NULL,
 task_id TEXT NOT NULL, proposal_id TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_intents (
 issue_id TEXT PRIMARY KEY REFERENCES issues(id), request_key TEXT NOT NULL, digest TEXT NOT NULL,
 payload TEXT NOT NULL, proposal_id TEXT NOT NULL, project_id TEXT NOT NULL, target_root TEXT NOT NULL,
 task_id TEXT NOT NULL, event_id TEXT NOT NULL, task_text TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_leases (
 issue_id TEXT PRIMARY KEY REFERENCES issues(id), actor_id TEXT NOT NULL, token TEXT NOT NULL,
 issue_revision INTEGER NOT NULL, expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS feedback_lease_actor ON analysis_leases(actor_id,expires_at);
CREATE INDEX IF NOT EXISTS feedback_proposal ON proposals(issue_id,seq);
CREATE INDEX IF NOT EXISTS feedback_fingerprint ON issues(fingerprint);
CREATE INDEX IF NOT EXISTS feedback_observation_fingerprint ON observations(fingerprint,created_at);
CREATE INDEX IF NOT EXISTS feedback_status ON issues(status,last_seen);
CREATE INDEX IF NOT EXISTS feedback_membership ON memberships(issue_id);
CREATE INDEX IF NOT EXISTS feedback_clarification ON clarifications(observation_id);
CREATE INDEX IF NOT EXISTS feedback_audit ON audit(issue_id,seq);
CREATE INDEX IF NOT EXISTS feedback_audit_related ON audit(related_issue_id,seq);
"""


def comparison_outcome(plan,comparison,ordinary_verdict=None):
    """Classify a declared matched comparison; never infer causal proof or checks_passed."""
    if comparison.get("after_guard")=="failed":
        outcome="reported_regression"
    elif ordinary_verdict=="checks_failed":
        outcome="ordinary_checks_failed"
    elif (comparison.get("after_guard")!="passed" or comparison["conditions_match"]!="same" or plan["baseline_exposure"]!="exercised"
            or plan["baseline_signal"]!="present" or comparison["after_exposure"]!="exercised"
            or comparison["after_signal"]=="unknown"):
        outcome="inconclusive"
    else:
        outcome={"present":"still_present","reduced":"reported_reduced","absent":"reported_absent"}[comparison["after_signal"]]
    meets=outcome=="reported_absent" or outcome=="reported_reduced" and plan["success_target"]=="reduced_or_absent"
    return {"outcome":outcome,"meets_declared_target":meets}


def _task_words(issue, title, p, reason):
    """The task made of an approved proposal: what is wrong first, the codes last."""
    lines = [title, p["proposed_change"], "Где можно менять: " + p["write_scope"], "Готово, когда: " + p["acceptance_criteria"]]
    if p.get("correction_target"):
        lines.append(f"Что исправляем: {TARGET_WORDS[p['correction_target']['kind']]}, {p['correction_target']['reference']} "
                     "(это не разрешение на запись)")
    if p.get("evidence_confidence", "unknown") != "unknown":
        lines.append("Насколько это известно, по словам автора: " + CONFIDENCE_WORDS[p["evidence_confidence"]])
    if p.get("evaluation_plan"):
        plan = p["evaluation_plan"]
        lines += [f"Как потом сравнить, помогло ли (это ещё не сделано): случай {plan['case_id']}, условия {plan['conditions_id']}: {plan['conditions']}",
                  f"Как было: сообщение {plan['baseline_observation_id']}, проверка {plan['baseline_ref']}", "Что смотреть: " + plan["measure"],
                  "Чего ждём: " + SUCCESS_WORDS[plan["success_target"]], "Что должно работать как раньше: " + plan["guard_success_criterion"]]
    # an empty line between them: the page shows the text as Markdown
    return "\n\n".join([*lines, "Почему владелец одобрил: " + reason, f"Из Курилки: жалоба {issue}, предложение {p['id']}"])


def evaluation_baseline_ready(plan):
    return not plan or plan["baseline_exposure"]=="exercised" and plan["baseline_signal"]=="present" and bool(plan.get("guard_success_criterion"))


class Conflict(ValueError):
    """Stale revision or idempotency key with a different payload."""


class StorageUnavailable(ValueError):
    """Read or write failed; never claim that a record was saved."""


def _analysis_now():
    return datetime.now(timezone.utc)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _id(prefix):
    return prefix + "-" + uuid.uuid4().hex


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


_CREDENTIAL = re.compile(r"(?i)(?:authorization\s*[:=]\s*(?:bearer|basic)\s+|(?:api[_ -]?key|password|secret|access[_ -]?token)\s*[:=]\s*['\"]?\S{5,}|sk-[a-zA-Z0-9_-]{12,}|gh[pousr]_[a-zA-Z0-9]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def _text(value, label, maxlen=2000, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or len(value) > maxlen or (required and not value.strip()):
        raise ValueError(f"{label}: expected {'nonempty ' if required else ''}text up to {maxlen} characters")
    if _CREDENTIAL.search(value) or "\0" in value:
        raise ValueError(f"{label}: remove credentials or binary contents before reporting")
    return value.strip()


def _token(value, label="idempotency_key"):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", value) or _CREDENTIAL.search(value):
        raise ValueError(f"Invalid {label}")
    return value


def _normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _guard_path(root: Path, path: Path):
    # Reject redirected metadata/store paths, even when they resolve inside another project.
    if not is_inside(path.resolve(), root.resolve()):
        raise ValueError("Feedback store escapes its authorized root")
    for p in (path.parent, path, Path(str(path)+"-wal"), Path(str(path)+"-shm"), Path(str(path)+"-journal")):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise ValueError("Feedback store cannot use links")


class FeedbackStore:
    def __init__(self, path, root, scope, actor, owner=False, companion=None):
        if owner and actor != "owner" or not owner and not re.fullmatch(r"agent:(?:[A-Za-z0-9_.:-]{1,100}|[А-Яа-яЁё0-9_.:-]{1,100})", actor):
            raise ValueError("Invalid bound feedback actor")
        self.path, self.root, self.scope = Path(path), Path(root), scope
        self.actor, self.owner, self.companion = actor, owner, companion

    @classmethod
    def project(cls, root, actor, *, owner=False):
        root = Path(root).resolve()
        manifest = root / ".buildbible/project.json"
        if not manifest.is_file():
            raise ValueError("Feedback requires an available registered project")
        _guard_path(root, manifest)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(data,dict) or not isinstance(data.get("id"),str) or not isinstance(data.get("metadata",{}),dict):
            raise ValueError("Invalid project metadata")
        project_id = data["id"]
        validate_safe_id(project_id)
        companion = root if data.get("metadata", {}).get("layout") == "companion" else None
        if not owner and companion is None:
            raise ValueError("Agent feedback requires a connected companion")
        return cls(root / ".buildbible/feedback.sqlite3", root, project_id, actor, owner, companion)

    @classmethod
    def studio(cls, state_dir):
        root = Path(state_dir).resolve()
        return cls(root / "feedback.sqlite3", root, None, "owner", True)

    @contextmanager
    def _connect(self, write=False):
        _guard_path(self.root, self.path)
        if not write and not self.path.exists():
            yield None
            return
        conn = None
        try:
            if write:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            uri = self.path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
            conn = sqlite3.connect(uri, uri=True, timeout=15, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.create_function("feedback_fold",1,_normalize,deterministic=True)
            conn.execute("PRAGMA foreign_keys=ON")
            if write:
                conn.executescript(SCHEMA)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("INSERT OR IGNORE INTO metadata VALUES('schema','2')")
                conn.execute("INSERT OR IGNORE INTO metadata VALUES('scope',?)", (_json(self.scope),))
            else:
                conn.execute("BEGIN")  # coherent read snapshot, including counts and pages
            meta = dict(conn.execute("SELECT name,value FROM metadata").fetchall())
            if meta.get("scope") != _json(self.scope) or meta.get("schema") not in ("1","2"):
                raise StorageUnavailable("Feedback store schema or scope mismatch; nothing confirmed")
            if write and meta["schema"]=="1":
                conn.execute("UPDATE metadata SET value='2' WHERE name='schema'")
            yield conn
            if write:
                conn.commit()
        except (sqlite3.Error, OSError) as exc:
            if conn is not None and conn.in_transaction:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            raise StorageUnavailable("Feedback storage unavailable; nothing confirmed. Retry with the same key after checking storage.") from exc
        except BaseException:
            if conn is not None and conn.in_transaction:
                conn.rollback()
            raise
        finally:
            if conn is not None:
                conn.close()

    def _call(self, operation, key, payload, mutate):
        key = _token(key)
        digest = hashlib.sha256(_json(payload).encode()).hexdigest()
        with self._connect(True) as conn:
            saved = conn.execute("SELECT digest,answer FROM receipts WHERE actor_id=? AND operation=? AND request_key=?",
                                 (self.actor,operation,key)).fetchone()
            if saved:
                if saved["digest"] != digest:
                    raise Conflict("Idempotency key already used with a different payload")
                return json.loads(saved["answer"])
            answer = mutate(conn)
            conn.execute("INSERT INTO receipts VALUES(?,?,?,?,?)", (self.actor,operation,key,digest,_json(answer)))
            return answer

    def _audit(self, conn, issue, action, payload, related=None):
        ident=_id("fe")
        conn.execute("INSERT INTO audit(id,issue_id,related_issue_id,action,actor_id,created_at,payload) VALUES(?,?,?,?,?,?,?)",
                     (ident,issue,related,action,self.actor,_now(),_json(payload)))
        return ident

    @staticmethod
    def _row(conn, issue):
        if not isinstance(issue,str) or not re.fullmatch(r"fi-[a-f0-9]{32}",issue):
            raise ValueError("Invalid feedback issue ID")
        row = conn.execute("SELECT * FROM issues WHERE id=?", (issue,)).fetchone() if conn else None
        if not row:
            raise ValueError("Feedback issue not found in authorized scope")
        return dict(row)

    @staticmethod
    def _rev(row, expected):
        if type(expected) is not int or expected != row["revision"]:
            raise Conflict("Issue revision changed; reload before deciding")
        if row["status"] == "DUPLICATE":
            raise ValueError("Merged issue is historical; use the active issue")

    @staticmethod
    def _has_b(conn):
        return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='proposals'").fetchone())

    @staticmethod
    def _pending(conn, issue):
        return conn.execute("SELECT * FROM task_intents WHERE issue_id=? AND state='reserved'",(issue,)).fetchone()

    @staticmethod
    def _linked(conn, issue):
        return conn.execute("SELECT * FROM task_links WHERE issue_id=?",(issue,)).fetchone()

    def _freeze(self,conn,issue,linked=False):
        if self._pending(conn,issue):
            raise Conflict("Task creation is reserved; resume the exact previous owner request first")
        if linked and self._linked(conn,issue):
            raise Conflict("Issue already links to ordinary task; read its lifecycle instead")

    @staticmethod
    def _proposal_view(row):
        if not row:
            return None
        result=dict(row);result.update(json.loads(result.pop("payload")))
        # Defaults only on read, never in the request fingerprint or persisted
        # historical payload. Legacy receipts remain byte-compatible.
        result.setdefault("correction_target",None)
        result.setdefault("evidence_confidence","unknown")
        result.setdefault("evaluation_plan",None)
        return result

    @staticmethod
    def _latest(conn,issue):
        return FeedbackStore._proposal_view(conn.execute("SELECT * FROM proposals WHERE issue_id=? ORDER BY seq DESC LIMIT 1",(issue,)).fetchone())

    def _payload(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Feedback must be an object")
        fields = {"category", "title", "actual", "expected", "steps", "impact", "component_id", "operation_id",
                  "version", "harness_version", "adapter_version", "task_id", "run_id", "job_id", "frequency",
                  "workaround", "confidence", "evidence_refs"}
        if set(payload)-fields:
            raise ValueError("Unknown or unauthorized feedback fields")
        out = {k:_text(v,k,120 if k.endswith("_id") or k.endswith("version") else 4000)
               for k,v in payload.items() if k != "evidence_refs"}
        out["title"] = _text(out.get("title"),"title",200,True)
        out["actual"] = _text(out.get("actual"),"actual",4000,True)
        if out.get("category") not in CATEGORIES:
            raise ValueError("Unknown feedback category")
        out.setdefault("impact","unknown")
        if out["impact"] not in IMPACTS:
            raise ValueError("Unknown impact")
        if out.get("confidence") not in (None,"unknown","observed","reproduced"):
            raise ValueError("Unknown confidence")
        refs = payload.get("evidence_refs",[])
        if not isinstance(refs,list) or len(refs)>8:
            raise ValueError("At most eight authorized resource IDs")
        if any(not isinstance(ref,str) or not re.fullmatch(r"(?:res:[a-f0-9]{12}|asset:(?!\.)[\w.-]{1,80})",ref) for ref in refs):
            raise ValueError("Use scoped workspace resource IDs, not paths or URLs")
        out["evidence_refs"] = list(dict.fromkeys(refs))
        return out

    def _validate_refs(self, refs):
        if refs and self.companion is None:
            raise ValueError("Workspace resources require a connected project")
        if refs:
            from .workspace import workspace_resource
            # Deliberately allow only product and companion assets; extra/private sources are excluded.
            for ref in refs:
                workspace_resource(self.companion, ref, allowed_sources={"product","companion","assets"})

    def report(self, key, payload):
        data = self._payload(payload)
        # Exact deterministic candidate, NOT a decision to merge or confirm.
        fp = hashlib.sha256(_json([self.scope, data["category"], _normalize(data.get("component_id")),
              _normalize(data.get("operation_id")), _normalize(data.get("version")),
              _normalize(data.get("harness_version")), _normalize(data.get("adapter_version")),
              _normalize(data["title"]), _normalize(data["actual"])]).encode()).hexdigest()
        def create(conn):
            self._validate_refs(data["evidence_refs"])
            issue, obs, now = _id("fi"), _id("fo"), _now()
            conn.execute("INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)",
                         (issue,data["title"],data["category"],data.get("component_id"),data.get("version"),
                          data["impact"],fp,"NEW",now,now,1))
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?)",
                         (obs,issue,self.actor,now,_json(data),fp))
            conn.execute("INSERT INTO memberships VALUES(?,?)",(obs,issue))
            self._audit(conn,issue,"report",{"observation_id":obs})
            return {"observation_id":obs,"issue_id":issue,"received_at":now,"revision":1,"scope":self.scope}
        return self._call("report",key,data,create)

    def clarify(self, obs, key, text):
        if not isinstance(obs,str) or not re.fullmatch(r"fo-[a-f0-9]{32}",obs):
            raise ValueError("Invalid observation ID")
        text = _text(text,"clarification",4000,True)
        def add(conn):
            row = conn.execute("SELECT o.actor_id,m.issue_id FROM observations o JOIN memberships m ON m.observation_id=o.id WHERE o.id=?",(obs,)).fetchone()
            if not row or not self.owner and self.actor != row["actor_id"]:
                raise ValueError("Observation not found or clarification not authorized")
            self._freeze(conn,row["issue_id"])
            ident = _id("fc")
            conn.execute("INSERT INTO clarifications VALUES(?,?,?,?,?)",(ident,obs,self.actor,_now(),text))
            conn.execute("UPDATE issues SET revision=revision+1,last_seen=?,status=CASE WHEN status IN ('APPROVED','PROPOSED','OWNER_REVIEW') THEN 'TRIAGE' ELSE status END WHERE id=?",(_now(),row["issue_id"]))
            self._audit(conn,row["issue_id"],"clarify",{"observation_id":obs,"clarification_id":ident})
            self._release_lease(conn,row["issue_id"],"new clarification")
            return {"clarification_id":ident,"observation_id":obs,"issue_id":row["issue_id"]}
        return self._call("clarify:"+obs,key,{"text":text},add)

    def decide(self, issue, key, body):
        if not self.owner:
            raise ValueError("Only owner may decide feedback issues")
        if not isinstance(body,dict):
            raise ValueError("Decision must be an object")
        action=body.get("action")
        status_map={"triage":"TRIAGE","needs_info":"NEEDS_INFO","defer":"DEFERRED","reject":"REJECTED","external":"EXTERNAL","reopen":"REOPENED"}
        extra={"merge":{"source_issue_id","source_revision"},"split":{"observation_ids"},"approve":{"proposal_id"}}
        if not isinstance(action,str) or (action not in status_map and action not in extra):
            raise ValueError("Unknown or unavailable owner action")
        if set(body)-({"action","expected_revision","reason"}|extra.get(action,set())):
            raise ValueError("Unknown decision fields")
        reason=_text(body.get("reason"),"reason",2000,True)
        payload={**body,"reason":reason}
        def edit(conn):
            row=self._row(conn,issue); self._rev(row,body.get("expected_revision"))
            self._freeze(conn,issue,linked=True)
            now=_now(); target=issue; related=None
            if action=="approve":
                proposal=self._latest(conn,issue)
                if (not proposal or proposal["id"]!=body.get("proposal_id") or proposal["issue_revision"]!=row["revision"]
                        or row["status"]!="PROPOSED"):
                    raise Conflict("Proposal revision is stale; inspect the current proposal")
                if not evaluation_baseline_ready(proposal.get("evaluation_plan")):
                    raise Conflict("Evaluation baseline not established or guard missing: record an exercised case with the obstacle present and preserved-behavior criterion in a new proposal revision before approving")
                conn.execute("INSERT INTO approvals VALUES(?,?,?,?) ON CONFLICT(issue_id) DO UPDATE SET proposal_id=excluded.proposal_id,issue_revision=excluded.issue_revision,created_at=excluded.created_at",
                             (issue,proposal["id"],row["revision"]+1,now))
                conn.execute("UPDATE issues SET status='APPROVED' WHERE id=?",(issue,))

            elif action=="merge":
                src=body.get("source_issue_id")
                if src==issue:
                    raise ValueError("Cannot merge an issue into itself")
                source=self._row(conn,src); self._rev(source,body.get("source_revision"))
                self._freeze(conn,src,linked=True)
                conn.execute("UPDATE memberships SET issue_id=? WHERE issue_id=?",(issue,src))
                conn.execute("UPDATE issues SET status='DUPLICATE',duplicate_of=?,revision=revision+1,last_seen=? WHERE id=?",(issue,now,src))
                related=src
                if row["status"] in ("PROPOSED","APPROVED","OWNER_REVIEW"):
                    conn.execute("UPDATE issues SET status='TRIAGE' WHERE id=?",(issue,))
            elif action=="split":
                ids=body.get("observation_ids")
                if not isinstance(ids,list) or not ids or len(ids)>500 or not all(isinstance(x,str) for x in ids):
                    raise ValueError("Choose observations to split")
                current={r[0] for r in conn.execute("SELECT observation_id FROM memberships WHERE issue_id=?",(issue,))}
                if not set(ids)<current:
                    raise ValueError("Split must leave observations on both issues")
                target=_id("fi")
                initial=conn.execute("SELECT * FROM observations WHERE id=?",(ids[0],)).fetchone()
                p=json.loads(initial["payload"])
                conn.execute("INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)",
                             (target,p["title"],p["category"],p.get("component_id"),p.get("version"),p["impact"],
                              initial["fingerprint"],"NEW",initial["created_at"],now,1))
                conn.executemany("UPDATE memberships SET issue_id=? WHERE observation_id=?",[(target,i) for i in set(ids)])
                related=target
                if row["status"] in ("PROPOSED","APPROVED","OWNER_REVIEW"):
                    conn.execute("UPDATE issues SET status='TRIAGE' WHERE id=?",(issue,))
            else:
                conn.execute("UPDATE issues SET status=? WHERE id=?",(status_map[action],issue))
            conn.execute("UPDATE issues SET revision=revision+1,last_seen=? WHERE id=?",(now,issue))
            self._audit(conn,issue,action,payload,related)
            self._release_lease(conn,issue,"owner decision")
            if action=="merge":
                self._release_lease(conn,related,"owner merge")
            return {"issue_id":target,"revision":self._row(conn,target)["revision"],"related_issue_id":related}
        return self._call("decision:"+issue,key,payload,edit)

    def propose(self,issue,key,body):
        if not isinstance(body,dict):
            raise ValueError("Proposal must be an object")
        fields={"expected_revision","source_observation_ids","classification","confirmed_facts","hypotheses",
                "reproduction","alternatives","proposed_change","write_scope","risks","estimated_effort","acceptance_criteria","batch_token",
                "correction_target","evidence_confidence","evaluation_plan"}
        if set(body)-fields:
            raise ValueError("Unknown proposal fields")
        ids=body.get("source_observation_ids")
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or not all(isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):
            raise ValueError("Choose 1–100 distinct source observations")
        data={"source_observation_ids":ids,"expected_revision":body.get("expected_revision")}
        for field in fields-{"source_observation_ids","expected_revision","batch_token","correction_target","evidence_confidence","evaluation_plan"}:
            if field in body or field in ("proposed_change","write_scope","acceptance_criteria"):
                data[field]=_text(body.get(field),field,4000,field in ("proposed_change","write_scope","acceptance_criteria"))
        if "correction_target" in body:
            target=body["correction_target"]
            if not isinstance(target,dict) or set(target)!={"kind","reference"} or target.get("kind") not in CORRECTION_TARGETS:
                raise ValueError("Choose a correction target kind and exact textual reference; no permissions")
            ref=_text(target["reference"],"correction target reference",240,True)
            if any(ch in ref for ch in ("\n","\r","\t")):
                raise ValueError("Correction target reference must be a single line")
            data["correction_target"]={"kind":target["kind"],"reference":ref}
        if "evidence_confidence" in body:
            confidence=body["evidence_confidence"]
            if confidence not in EVIDENCE_CONFIDENCES:
                raise ValueError("Evidence confidence: unknown, fact or reproduction")
            if confidence in ("fact","reproduction") and not data.get("confirmed_facts"):
                raise ValueError("State the confirmed facts for this declared confidence")
            if confidence=="reproduction" and data.get("reproduction")!="reproduced":
                raise ValueError("Reproduction confidence requires declared reproduced status")
            data["evidence_confidence"]=confidence
        if "evaluation_plan" in body:
            plan=body["evaluation_plan"]
            fields_plan={"case_id","conditions_id","conditions","baseline_observation_id","baseline_ref",
                         "baseline_exposure","baseline_signal","measure","success_target","guard_success_criterion"}
            if not isinstance(plan,dict) or set(plan)!=fields_plan:
                raise ValueError("Evaluation plan needs exact case/conditions, baseline observation/ref, exposure, measure and target")
            plan=dict(plan)
            for name,size in (("case_id",120),("conditions_id",120),("conditions",2000),("baseline_observation_id",80),("baseline_ref",240),("measure",1000),("guard_success_criterion",1000)):
                plan[name]=_text(plan[name],name,size,True)
                if name in ("case_id","conditions_id","baseline_ref") and any(ch in plan[name] for ch in ("\n","\r","\t")):
                    raise ValueError("Evaluation identifiers must be single-line text")
            if plan["baseline_observation_id"] not in ids:
                raise ValueError("Evaluation baseline observation must be one selected source observation")
            if plan["baseline_exposure"] not in ("exercised","not_exercised","unknown") or plan["baseline_signal"] not in ("present","absent","unknown") or plan["success_target"] not in ("absent","reduced_or_absent"):
                raise ValueError("Unknown evaluation exposure, signal or declared target")
            data["evaluation_plan"]=plan
        if body.get("batch_token") is not None:
            data["batch_token"]=_token(body["batch_token"],"batch_token")
        if data.get("reproduction") not in ("reproduced","observed","not_reproduced","unknown"):
            raise ValueError("Separate reproduced, observed, not_reproduced and unknown")
        if not data.get("confirmed_facts") and not data.get("hypotheses"):
            raise ValueError("State facts or explicitly labelled hypotheses")
        def add(conn):
            row=self._row(conn,issue);self._rev(row,data["expected_revision"])
            self._freeze(conn,issue,linked=True)
            if row["status"] in ("DEFERRED","REJECTED","EXTERNAL"):
                raise Conflict("Owner closed the issue; explicit owner reopen is required before a new proposal")
            self._check_lease(conn,issue,data.get("batch_token"),row["revision"])
            actual={r[0] for r in conn.execute("SELECT observation_id FROM memberships WHERE issue_id=?",(issue,))}
            if not set(ids)<=actual:
                raise ValueError("Proposal observation belongs to another or historical issue")
            revision=conn.execute("SELECT coalesce(max(revision),0)+1 FROM proposals WHERE issue_id=?",(issue,)).fetchone()[0]
            ident=_id("fp");now=_now()
            payload={k:v for k,v in data.items() if k not in ("expected_revision","batch_token")}
            conn.execute("INSERT INTO proposals(id,issue_id,revision,issue_revision,actor_id,created_at,payload) VALUES(?,?,?,?,?,?,?)",
                         (ident,issue,revision,row["revision"]+1,self.actor,now,_json(payload)))
            conn.execute("UPDATE issues SET status='PROPOSED',revision=revision+1,last_seen=? WHERE id=?",(now,issue))
            self._audit(conn,issue,"propose",{"proposal_id":ident,"proposal_revision":revision,"source_observation_ids":ids})
            self._release_lease(conn,issue,"proposal submitted")
            return {"issue_id":issue,"proposal_id":ident,"proposal_revision":revision,"revision":row["revision"]+1}
        return self._call("propose:"+issue,key,data,add)

    def _release_lease(self,conn,issue,reason):
        old=conn.execute("SELECT actor_id FROM analysis_leases WHERE issue_id=?",(issue,)).fetchone()
        if old:
            conn.execute("DELETE FROM analysis_leases WHERE issue_id=?",(issue,))
            self._audit(conn,issue,"analysis_release",{"worker":old["actor_id"],"reason":reason})

    def _check_lease(self,conn,issue,token,revision):
        lease=conn.execute("SELECT * FROM analysis_leases WHERE issue_id=?",(issue,)).fetchone()
        if self.owner:
            return  # explicit owner proposal supersedes current analysis, revision is still checked
        if lease:
            if (lease["actor_id"]!=self.actor or lease["token"]!=token or
                    lease["issue_revision"]!=revision or lease["expires_at"]<=_analysis_now().isoformat()):
                raise Conflict("Analysis lease changed or expired; resume or take a current batch")
        elif token:
            raise Conflict("Analysis lease no longer exists")

    def take_batch(self,key,limit=20,lease_seconds=900):
        """A bounded review lease, NOT a work claim or a new job scheduler."""
        if self.owner:
            raise ValueError("Manual owner review does not need an agent lease")
        if type(limit) is not int or not 1<=limit<=20 or type(lease_seconds) is not int or not 1<=lease_seconds<=900:
            raise ValueError("Batch up to 20 issues and 15 minutes")
        data={"limit":limit,"lease_seconds":lease_seconds}
        def reserve(conn):
            now=_analysis_now();stamp=now.isoformat()
            if conn.execute("SELECT 1 FROM analysis_leases WHERE actor_id=? AND expires_at>?",(self.actor,stamp)).fetchone():
                raise Conflict("Already holding an analysis batch; use feedback_batch_status or release it")
            rows=conn.execute("""SELECT i.id,i.revision,i.title FROM issues i
                LEFT JOIN analysis_leases l ON l.issue_id=i.id
                WHERE i.status IN ('NEW','REOPENED') AND (l.issue_id IS NULL OR l.expires_at<=?)
                AND NOT EXISTS (SELECT 1 FROM task_links t WHERE t.issue_id=i.id)
                AND NOT EXISTS (SELECT 1 FROM task_intents t WHERE t.issue_id=i.id AND t.state='reserved')
                ORDER BY i.first_seen,i.id LIMIT ?""",(stamp,limit)).fetchall()
            if not rows:
                return {"token":None,"issues":[],"expires_at":None}
            token=_id("fbatch");until=(now+timedelta(seconds=lease_seconds)).isoformat()
            items=[]
            for row in rows:
                if conn.execute("SELECT 1 FROM analysis_leases WHERE issue_id=?",(row["id"],)).fetchone():
                    self._release_lease(conn,row["id"],"lease expired")
                conn.execute("INSERT INTO analysis_leases VALUES(?,?,?,?,?)",(row["id"],self.actor,token,row["revision"],until))
                self._audit(conn,row["id"],"analysis_take",{"expires_at":until,"revision":row["revision"]})
                items.append({"issue_id":row["id"],"revision":row["revision"],"title":row["title"]})
            return {"token":token,"issues":items,"expires_at":until}
        return self._call("analysis_take",key,data,reserve)

    def batch_status(self):
        if self.owner:
            raise ValueError("Manual owner review does not need an agent lease")
        with self._connect() as conn:
            if conn is None or not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_leases'").fetchone():
                return {"token":None,"issues":[],"expires_at":None}
            rows=conn.execute("SELECT l.*,i.title FROM analysis_leases l JOIN issues i ON i.id=l.issue_id WHERE l.actor_id=? AND l.expires_at>? ORDER BY i.first_seen",
                              (self.actor,_analysis_now().isoformat())).fetchall()
            if not rows:
                return {"token":None,"issues":[],"expires_at":None}
            return {"token":rows[0]["token"],"expires_at":rows[0]["expires_at"],
                    "issues":[{"issue_id":r["issue_id"],"revision":r["issue_revision"],"title":r["title"]} for r in rows]}

    def release_batch(self,key,token):
        if self.owner:
            raise ValueError("Use the owning analysis agent to release a batch")
        token=_token(token,"batch_token")
        def release(conn):
            rows=conn.execute("SELECT issue_id FROM analysis_leases WHERE actor_id=? AND token=?",(self.actor,token)).fetchall()
            for row in rows:
                self._release_lease(conn,row["issue_id"],"agent released batch")
            return {"released":len(rows),"token":token}
        return self._call("analysis_release",key,{"token":token},release)

    def _authorize_target(self,target,body):
        if not self.owner or not isinstance(target,FeedbackStore) or not target.owner or target.scope is None:
            raise ValueError("Only owner may choose a registered destination project")
        if self.scope is not None and target.scope!=self.scope:
            raise ValueError("Project feedback cannot link across scopes")
        if body.get("target_project_id")!=target.scope:
            raise ValueError("Explicit destination project is required")

    def task_candidates(self,limit=100,offset=0):
        if not self.owner:
            raise ValueError("Only owner may choose a destination task")
        if type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or offset<0:
            raise ValueError("Invalid task pagination")
        from .feedback_work import task_rows
        rows=task_rows(self)
        return {"project_id":self.scope,"total":len(rows),"tasks":[{**r,"title":r["title"][:300]} for r in rows[offset:offset+limit]]}

    def link_task(self,issue,key,body,target):
        if not isinstance(body,dict) or set(body)!={"expected_revision","task_id","reason","target_project_id"}:
            raise ValueError("Link needs exact revision, task, destination and reason")
        self._authorize_target(target,body)
        reason=_text(body["reason"],"reason",2000,True)
        data={**body,"reason":reason}
        def link(conn):
            row=self._row(conn,issue);self._rev(row,data["expected_revision"])
            self._freeze(conn,issue,linked=True)
            from .feedback_work import find_task
            task=find_task(target,data["task_id"])
            now=_now();proposal=self._latest(conn,issue)
            if proposal and row["status"]=="APPROVED" and not evaluation_baseline_ready(proposal.get("evaluation_plan")):
                raise Conflict("Approved evaluation baseline needs a new revision before linking")
            conn.execute("INSERT INTO task_links VALUES(?,?,?,?,?,?)",(issue,target.scope,str(target.root),task["id"],
                         proposal["id"] if proposal and row["status"]=="APPROVED" else None,now))
            conn.execute("UPDATE issues SET status='LINKED',revision=revision+1,last_seen=? WHERE id=?",(now,issue))
            self._audit(conn,issue,"link",{**data,"task_id":task["id"]})
            self._release_lease(conn,issue,"owner links task")
            return {"issue_id":issue,"task_id":task["id"],"project_id":target.scope,"revision":row["revision"]+1}
        return self._call("link:"+issue,key,data,link)

    def create_task(self,issue,key,body,target, *, native_create=None):
        """Reserve in SQLite, append/read back one owner event, then link in SQLite.

        A crash between journal append and link is intentionally visible as a
        durable reservation. Only the exact original key/body can resume it.
        """
        if not isinstance(body,dict) or set(body)!={"expected_revision","proposal_id","target_project_id","reason"}:
            raise ValueError("Create needs exact approved revision, proposal, destination and reason")
        self._authorize_target(target,body)
        if target.companion is None and native_create is None:
            raise ValueError("Native creation requires the registered owner task service")
        key=_token(key);reason=_text(body["reason"],"reason",2000,True)
        data={**body,"reason":reason}
        digest=hashlib.sha256(_json(data).encode()).hexdigest()
        op="create:"+issue
        with self._connect(True) as conn:
            saved=conn.execute("SELECT digest,answer FROM receipts WHERE actor_id=? AND operation=? AND request_key=?",
                               (self.actor,op,key)).fetchone()
            if saved:
                if saved["digest"]!=digest:
                    raise Conflict("Creation key already used with a different payload")
                return json.loads(saved["answer"])
            prior=conn.execute("SELECT * FROM task_intents WHERE issue_id=?",(issue,)).fetchone()
            if prior:
                if (prior["request_key"]!=key or prior["digest"]!=digest or prior["target_root"]!=str(target.root)
                    or prior["event_id"].startswith("native-fb-")!=(target.companion is None)):
                    raise Conflict("Creation already reserved; use the original request and destination")
                intent=dict(prior)
            else:
                row=self._row(conn,issue);self._rev(row,data["expected_revision"])
                self._freeze(conn,issue,linked=True)
                p=self._latest(conn,issue)
                approval=conn.execute("SELECT * FROM approvals WHERE issue_id=?",(issue,)).fetchone()
                if (not p or not approval or row["status"]!="APPROVED" or p["id"]!=data["proposal_id"]
                        or approval["proposal_id"]!=p["id"] or approval["issue_revision"]!=row["revision"]):
                    raise Conflict("No current owner approval of this exact proposal revision")
                if not evaluation_baseline_ready(p.get("evaluation_plan")):
                    raise Conflict("Approved evaluation baseline needs a new revision before creating a task")
                identity=hashlib.sha256(_json([self.scope,issue,p["id"],target.scope]).encode()).hexdigest()[:24]
                task_id="fb-"+identity
                text=_task_words(issue,row["title"],p,reason)
                if target.companion is None and len(text)>20000:
                    raise ValueError("Approved native task context exceeds supported length; shorten proposal and approve a new revision before reserving")
                event_id="e-fb-"+identity
                if target.companion is None:
                    text=_json({"title":row["title"],
                                "acceptance_criteria":p["acceptance_criteria"],
                                "intent":text})
                    event_id="native-fb-"+identity
                intent={"issue_id":issue,"request_key":key,"digest":digest,"payload":_json(data),
                        "proposal_id":p["id"],"project_id":target.scope,"target_root":str(target.root),
                        "task_id":task_id,"event_id":event_id,"task_text":text,"state":"reserved","created_at":_now()}
                conn.execute("INSERT INTO task_intents VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",tuple(intent.values()))
                self._audit(conn,issue,"reserve_create",{"task_id":task_id,"project_id":target.scope,"proposal_id":p["id"]})
        if target.companion is None:
            from ..core.exceptions import TaskConflictError
            try:
                native_payload=json.loads(intent["task_text"])
                created=native_create(intent["project_id"],intent["task_id"],**native_payload,expected_root=Path(intent["target_root"]))
                if created.id!=intent["task_id"] or created.project_id!=intent["project_id"]:
                    raise Conflict("Native task readback mismatch; reservation stays pending")
            except TaskConflictError as exc:
                raise Conflict(str(exc)) from exc
        else:
            from .feedback_work import append_reserved
            append_reserved(target,intent)
        return self._finalize_creation(issue,key,intent,digest)

    def _finalize_creation(self,issue,key,intent,digest):
        op="create:"+issue
        with self._connect(True) as conn:
            saved=conn.execute("SELECT digest,answer FROM receipts WHERE actor_id=? AND operation=? AND request_key=?",
                               (self.actor,op,key)).fetchone()
            if saved:
                if saved["digest"]!=digest:
                    raise Conflict("Creation receipt changed")
                return json.loads(saved["answer"])
            pending=self._pending(conn,issue)
            if not pending or pending["digest"]!=digest or pending["task_id"]!=intent["task_id"]:
                raise Conflict("Creation reservation changed; reconcile the durable task")
            if self._linked(conn,issue):
                raise Conflict("Issue already links to another task")
            now=_now()
            conn.execute("INSERT INTO task_links VALUES(?,?,?,?,?,?)",(issue,intent["project_id"],intent["target_root"],
                         intent["task_id"],intent["proposal_id"],now))
            conn.execute("UPDATE task_intents SET state='linked' WHERE issue_id=?",(issue,))
            conn.execute("UPDATE issues SET status='LINKED',revision=revision+1,last_seen=? WHERE id=?",(now,issue))
            self._audit(conn,issue,"create_task",{"task_id":intent["task_id"],"project_id":intent["project_id"],"proposal_id":intent["proposal_id"],"event_id":intent["event_id"]})
            answer={"issue_id":issue,"task_id":intent["task_id"],"project_id":intent["project_id"],
                    "revision":self._row(conn,issue)["revision"]}
            if not intent["event_id"].startswith("native-fb-"):
                answer["event_id"]=intent["event_id"]
            conn.execute("INSERT INTO receipts VALUES(?,?,?,?,?)",(self.actor,op,key,digest,_json(answer)))
            return answer

    def linked_destination(self,issue):
        if not self.owner:
            raise ValueError("Only owner may inspect a destination")
        with self._connect() as conn:
            self._row(conn,issue)
            link=self._linked(conn,issue)
            if not link:
                raise Conflict("Link an ordinary task first")
            return link["project_id"]

    @staticmethod
    def _last_action(conn,issue,action):
        row=conn.execute("SELECT id,actor_id,created_at,payload FROM audit WHERE issue_id=? AND action=? ORDER BY seq DESC LIMIT 1",(issue,action)).fetchone()
        if row:
            data=dict(row);data.update(json.loads(data.pop("payload")))
            return data
        return None

    @contextmanager
    def _proof_guard(self,issue,target):
        """Serialize with ordinary cooperative writers, then take SQLite lock.

        Creation releases SQLite before taking the task guard; reads never
        acquire this guard with an open SQLite transaction.
        """
        if not self.owner or not isinstance(target,FeedbackStore) or not target.owner:
            raise ValueError("Only owner may verify accepted work")
        with self._connect() as conn:
            self._row(conn,issue)
            link=self._linked(conn,issue)
            if not link or link["project_id"]!=target.scope or link["target_root"]!=str(target.root):
                raise Conflict("Registered linked destination changed")
            task_id=link["task_id"]
        if target.companion:
            from .changes import _journal_lock
            with _journal_lock(target.companion):
                yield
        else:
            from ..storage.tasks_store import TasksStore
            from ..storage.safe_io import _exclusive_file_lock
            TasksStore.validate_create_once_id(task_id)
            path=target.root/".buildbible"/"tasks"/(task_id+".json")
            _guard_path(target.root,path)
            with _exclusive_file_lock(path):
                yield

    def _linked_proof(self,conn,issue,target,token):
        if not self.owner or not isinstance(target,FeedbackStore) or not target.owner:
            raise ValueError("Only owner may verify accepted work")
        self._freeze(conn,issue)
        link=self._linked(conn,issue)
        if not link or link["project_id"]!=target.scope or link["target_root"]!=str(target.root) or (self.scope is not None and self.scope!=target.scope):
            raise Conflict("Linked ordinary task or registered destination changed")
        from .feedback_work import task_proof
        try:
            proof=task_proof(target,link["task_id"])
        except (ValueError,OSError) as exc:
            raise Conflict("Ordinary task acceptance unavailable") from exc
        if not proof["accepted"] or proof["token"]!=token:
            raise Conflict("Ordinary acceptance changed; inspect the current task result and verify again")
        return proof

    @staticmethod
    def _proof_refs(target,refs):
        if not refs:
            return []
        if target.companion is None:
            raise ValueError("Native evidence uses ordinary accepted task stages; no arbitrary paths")
        from .workspace import workspace_resource
        out=[]
        for ref in refs:
            card=workspace_resource(target.companion,ref,allowed_sources={"product","companion","assets"})
            r=card.get("resource",{})
            sha=(card.get("inspect") or {}).get("sha256")
            if not r.get("revision") or not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{64}",sha):
                raise ValueError("Evidence resource has no bounded content hash; choose a captured or smaller reference")
            out.append({"id":ref,"revision":r["revision"],"sha256":sha})
        return out

    def _linked_evaluation(self,conn,issue):
        link=self._linked(conn,issue)
        if not link or not link["proposal_id"]:
            return None,None
        row=conn.execute("SELECT * FROM proposals WHERE issue_id=? AND id=?",(issue,link["proposal_id"])).fetchone()
        if not row:
            raise Conflict("Linked proposal revision unavailable")
        p=self._proposal_view(row)
        return (p["id"],p["evaluation_plan"]) if p["evaluation_plan"] else (None,None)

    def _compare_evaluation(self,conn,issue,data,proof,refs,revision):
        proposal_id,plan=self._linked_evaluation(conn,issue)
        comp=data.get("comparison")
        if not plan:
            if comp is not None:
                raise ValueError("No explicitly approved evaluation plan linked to this task")
            return None
        if comp is None:
            raise ValueError("This approved evaluation plan requires a matched comparison")
        if (comp["proposal_id"]!=proposal_id or comp["case_id"]!=plan["case_id"]
                or comp["conditions_id"]!=plan["conditions_id"] or comp["baseline_ref"]!=plan["baseline_ref"]):
            raise Conflict("Comparison must use the exact approved plan, case, conditions and baseline reference")
        accepted_refs=set(data["evidence_ids"])|{r["id"] for r in refs}
        if comp["after_ref"]==plan["baseline_ref"] or comp["after_ref"] not in accepted_refs:
            raise Conflict("Choose a distinct after reference from this accepted result's selected evidence")
        if comp["after_guard"] in ("passed","failed") and not comp["guard_ref"]:
            raise ValueError("A declared guard outcome needs selected accepted evidence and explanation")
        if comp["guard_ref"] and (comp["guard_ref"]==plan["baseline_ref"] or comp["guard_ref"] not in accepted_refs):
            raise Conflict("Guard reference must be selected current accepted evidence, not the baseline")
        if not plan.get("guard_success_criterion"):
            raise Conflict("The immutable approved plan has no preserved-behavior guard; prepare a new plan")
        for ref in {comp["after_ref"],comp["guard_ref"]}-{None,""}:
            if conn.execute("""SELECT 1 FROM audit WHERE issue_id=? AND action='compare_result'
                              AND json_extract(payload,'$.comparison.proposal_id')=?
                              AND (json_extract(payload,'$.comparison.after_ref')=? OR json_extract(payload,'$.comparison.guard_ref')=?) LIMIT 1""",
                            (issue,proposal_id,ref,ref)).fetchone():
                raise Conflict("After or guard evidence has already been compared; choose fresh independent evidence")
        result=comparison_outcome(plan,comp,ordinary_verdict=proof.get("verdict"))
        record={**comp,"baseline_exposure":plan["baseline_exposure"],"baseline_signal":plan["baseline_signal"],
                "success_target":plan["success_target"],"guard_success_criterion":plan["guard_success_criterion"],**result,"declared_comparison_only":True}
        ident=self._audit(conn,issue,"compare_result",{**data,"comparison":record,"comparison_revision":revision,
                          "proof":proof,"resource_versions":refs,**result})
        return {**record,"comparison_id":ident}

    def verify_resolution(self,issue,key,body,target):
        if not self.owner:
            raise ValueError("Only owner may verify accepted work")
        required={"expected_revision","proof_token","version","before","after","reason","evidence_ids","evidence_refs"}
        if not isinstance(body,dict) or not required<=set(body) or set(body)-(required|{"comparison"}):
            raise ValueError("Verification requires exact revisions, version, before/after and evidence")
        data={**body}
        for name,maxlen in (("proof_token",128),("version",120),("before",4000),("after",4000),("reason",2000)):
            data[name]=_text(body[name],name,maxlen,True)
        for name in ("evidence_ids","evidence_refs"):
            val=body[name]
            if not isinstance(val,list) or len(val)>(10 if name=="evidence_refs" else 100) or any(not isinstance(x,str) or not x or len(x)>180 for x in val) or len(set(val))!=len(val):
                raise ValueError("Select distinct bounded evidence identifiers")
        if "comparison" in body:
            comp=body["comparison"]
            fields_comp={"proposal_id","case_id","conditions_id","baseline_ref","after_ref","conditions_match","after_exposure","after_signal","note","after_guard","guard_ref","guard_note"}
            if not isinstance(comp,dict) or set(comp)!=fields_comp:
                raise ValueError("Comparison requires exact plan identifiers, distinct evidence, conditions and exposure")
            comp=dict(comp)
            for name,size in (("proposal_id",80),("case_id",120),("conditions_id",120),("baseline_ref",240),("after_ref",240),("note",2000),("guard_ref",240),("guard_note",2000)):
                comp[name]=_text(comp[name],name,size,name not in ("note","guard_ref"))
            if comp["conditions_match"] not in ("same","changed","unknown") or comp["after_exposure"] not in ("exercised","not_exercised","unknown") or comp["after_signal"] not in ("present","reduced","absent","unknown") or comp["after_guard"] not in ("passed","failed","unknown"):
                raise ValueError("Unknown comparison conditions, exposure, signal or guard outcome")
            data["comparison"]=comp
        def verify(conn):
            row=self._row(conn,issue);self._rev(row,data["expected_revision"])
            if row["status"] not in ("LINKED","REOPENED","VERIFIED"):
                raise Conflict("Reopen a resolved issue before verifying a new result")
            proof=self._linked_proof(conn,issue,target,data["proof_token"])
            if not set(data["evidence_ids"])<=set(proof["evidence_ids"]):
                raise Conflict("Evidence is not part of this accepted task result")
            if proof["kind"]=="connected" and not data["evidence_ids"] and not data["evidence_refs"]:
                raise ValueError("Select result evidence or a verified workspace reference")
            if row["status"]=="REOPENED":
                previous=self._last_action(conn,issue,"verify_result")
                if previous and previous["proof"]["token"]==proof["token"]:
                    raise Conflict("Reopened feedback needs a new ordinary accepted revision")
            refs=self._proof_refs(target,data["evidence_refs"])
            # Last proof read catches non-cooperative changes during resource inspection.
            self._linked_proof(conn,issue,target,data["proof_token"])
            revision=row["revision"]+1
            comparison=self._compare_evaluation(conn,issue,data,proof,refs,revision)
            if comparison and not comparison["meets_declared_target"]:
                # Preserve the attempt; inconclusive/reduced-but-insufficient
                # does not become verified, even if ordinary work was accepted.
                state="REOPENED" if row["status"]=="REOPENED" else "LINKED"
                conn.execute("UPDATE issues SET status=?,revision=?,last_seen=? WHERE id=?",(state,revision,_now(),issue))
                return {"issue_id":issue,"comparison_id":comparison["comparison_id"],"revision":revision,
                        "comparison_outcome":comparison["outcome"],"verified":False}
            record={**data,"verified_revision":revision,"proof":proof,"resource_versions":refs}
            if comparison:
                record["evaluation_comparison"]=comparison
            event=self._audit(conn,issue,"verify_result",record)
            conn.execute("UPDATE issues SET status='VERIFIED',revision=?,last_seen=? WHERE id=?",(revision,_now(),issue))
            answer={"issue_id":issue,"verification_id":event,"revision":revision}
            if comparison:
                answer.update(comparison_id=comparison["comparison_id"],comparison_outcome=comparison["outcome"],verified=True)
            return answer
        with self._proof_guard(issue,target):
            return self._call("verify:"+issue,key,data,verify)

    def resolve(self,issue,key,body,target):
        if not self.owner:
            raise ValueError("Only owner may record a resolution")
        if not isinstance(body,dict) or set(body)!={"expected_revision","proof_token","verification_id","reason","instruction"}:
            raise ValueError("Resolution needs current verification, reason and solution instruction")
        data={**body}
        for name,maxlen in (("proof_token",128),("verification_id",80),("reason",2000),("instruction",4000)):
            data[name]=_text(body[name],name,maxlen,True)
        def resolve(conn):
            row=self._row(conn,issue);self._rev(row,data["expected_revision"])
            proof=self._linked_proof(conn,issue,target,data["proof_token"])
            current=self._last_action(conn,issue,"verify_result")
            if (row["status"]!="VERIFIED" or not current or current["id"]!=data["verification_id"]
                    or current["verified_revision"]!=row["revision"] or current["proof"]["token"]!=proof["token"]):
                raise Conflict("Verification is historical; inspect the current accepted task and verify again")
            if self._proof_refs(target,current["evidence_refs"])!=current["resource_versions"]:
                raise Conflict("Evidence resource revision changed; verify again")
            self._linked_proof(conn,issue,target,data["proof_token"])
            revision=row["revision"]+1
            _,plan=self._linked_evaluation(conn,issue)
            comparison=current.get("evaluation_comparison")
            if plan and (not comparison or not comparison["meets_declared_target"]):
                raise Conflict("Approved evaluation needs a matched, exercised comparison meeting its declared target")
            record={**data,"resolved_revision":revision,"proof":proof,"version":current["version"]}
            if comparison:
                record["evaluation_comparison"]=comparison
            event=self._audit(conn,issue,"resolve_result",record)
            conn.execute("UPDATE issues SET status='RESOLVED',revision=?,last_seen=? WHERE id=?",(revision,_now(),issue))
            return {"issue_id":issue,"resolution_id":event,"revision":revision}
        with self._proof_guard(issue,target):
            return self._call("resolve:"+issue,key,data,resolve)

    def reopen_linked(self,issue,key,body):
        if not self.owner:
            raise ValueError("Only owner may reopen a linked issue")
        if not isinstance(body,dict) or set(body)!={"expected_revision","reason"}:
            raise ValueError("Reopening requires exact issue revision and reason")
        data={**body,"reason":_text(body["reason"],"reason",2000,True)}
        def reopen(conn):
            row=self._row(conn,issue);self._rev(row,data["expected_revision"]);self._freeze(conn,issue)
            if not self._linked(conn,issue) or row["status"] not in ("VERIFIED","RESOLVED"):
                raise Conflict("Only verified/resolved linked feedback can reopen here")
            revision=row["revision"]+1
            self._audit(conn,issue,"reopen_result",data)
            conn.execute("UPDATE issues SET status='REOPENED',revision=?,last_seen=? WHERE id=?",(revision,_now(),issue))
            return {"issue_id":issue,"revision":revision}
        return self._call("reopen_linked:"+issue,key,data,reopen)

    def list(self, *, status=None, category=None, component=None, version=None, actor=None, confidence=None,
             since=None, until=None, query="", limit=50, offset=0):
        if type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or not 0<=offset<=1000000:
            raise ValueError("Invalid pagination")
        filters=[]; params=[]
        for key,val,allowed in (("status",status,STATUSES),("category",category,CATEGORIES),("component_id",component,None)):
            if val:
                if allowed and val not in allowed:
                    raise ValueError("Unknown filter")
                filters.append(key+"=?");params.append(_text(val,key,120,True))
        if query:
            query=_text(query,"query",200,True)
            filters.append("(instr(feedback_fold(title),feedback_fold(?))>0 OR instr(feedback_fold(coalesce(component_id,'')),feedback_fold(?))>0)")
            params += [query,query]
        sub=[]
        for value,field in ((actor,"o.actor_id"),(version,"json_extract(o.payload,'$.version')"),
                            (confidence,"json_extract(o.payload,'$.confidence')")):
            if value:
                if field.endswith("confidence')") and value not in ("unknown","observed","reproduced"):
                    raise ValueError("Unknown confidence filter")
                sub.append(field+"=?");params.append(_text(value,"observation filter",120,True))
        if sub:
            filters.append("EXISTS (SELECT 1 FROM observations o JOIN memberships m ON m.observation_id=o.id WHERE m.issue_id=issues.id AND "+" AND ".join(sub)+")")
        if since:
            filters.append("last_seen>=?");params.append(date.fromisoformat(since).isoformat())
        if until:
            filters.append("last_seen<?");params.append((date.fromisoformat(until)+timedelta(days=1)).isoformat())
        where=" WHERE "+" AND ".join(filters) if filters else ""
        with self._connect() as conn:
            if conn is None:
                return {"scope":self.scope,"total":0,"issues":[],"counts":{},"observations":0}
            total=conn.execute("SELECT count(*) FROM issues"+where,params).fetchone()[0]
            linked_columns=", (SELECT task_id FROM task_links WHERE issue_id=issues.id) AS linked_task_id" if self._has_b(conn) else ", NULL AS linked_task_id"
            rows=[dict(r) for r in conn.execute("SELECT *,(SELECT count(*) FROM memberships WHERE issue_id=issues.id) AS observation_count"+linked_columns+" FROM issues"+where+" ORDER BY last_seen DESC,id DESC LIMIT ? OFFSET ?",[*params,limit,offset])]
            counts=dict(conn.execute("SELECT status,count(*) FROM issues"+where+" GROUP BY status",params).fetchall())
            observed=conn.execute("SELECT coalesce(sum((SELECT count(*) FROM memberships WHERE issue_id=issues.id)),0) FROM issues"+where,params).fetchone()[0]
            return {"scope":self.scope,"total":total,"issues":rows,"counts":counts,"observations":observed}

    def recurrences(self, *, min_observations=2, limit=20, offset=0):
        """Deterministic, scoped read of stored facts, not an incident classifier.

        Group original observation fingerprints even after manual merge/split.
        Context IDs are reported, not attested; a count is not cost or causality.
        """
        if (type(min_observations) is not int or not 2<=min_observations<=1000000 or
                type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or not 0<=offset<=1000000):
            raise ValueError("Invalid recurrence pagination or minimum observations")
        with self._connect() as conn:
            if conn is None:
                return {"scope":self.scope,"total":0,"groups":[]}
            total=conn.execute("""SELECT count(*) FROM (SELECT o.fingerprint FROM observations o
                                JOIN memberships m ON m.observation_id=o.id
                                GROUP BY o.fingerprint HAVING count(*)>=?)""",(min_observations,)).fetchone()[0]
            has_links=self._has_b(conn)
            linked_join="LEFT JOIN task_links tl ON tl.issue_id=i.id" if has_links else ""
            reopened_linked="tl.issue_id IS NOT NULL" if has_links else "0"
            open_predicate=f"(i.status IN ('NEW','TRIAGE','NEEDS_INFO','PROPOSED','OWNER_REVIEW','APPROVED') OR (i.status='REOPENED' AND NOT ({reopened_linked})))"
            rows=conn.execute(f"""
                WITH grouped AS (
                  SELECT o.fingerprint, count(*) AS observation_count,
                    count(DISTINCT o.actor_id) AS actor_count,count(DISTINCT m.issue_id) AS issue_count,
                    count(DISTINCT CASE WHEN {open_predicate} THEN i.id END) AS open_issue_count,
                    count(DISTINCT CASE WHEN i.status IN ('LINKED','VERIFIED') OR (i.status='REOPENED' AND ({reopened_linked})) THEN i.id END) AS linked_issue_count,
                    count(DISTINCT CASE WHEN i.status IN ('RESOLVED','REJECTED','EXTERNAL') THEN i.id END) AS closed_issue_count,
                    count(DISTINCT CASE WHEN i.status='DEFERRED' THEN i.id END) AS deferred_issue_count,
                    count(DISTINCT CASE WHEN i.status='DUPLICATE' THEN i.id END) AS duplicate_issue_count,
                    count(DISTINCT nullif(json_extract(o.payload,'$.task_id'),'')) AS task_count,
                    count(nullif(json_extract(o.payload,'$.task_id'),'')) AS task_context_observations,
                    count(DISTINCT nullif(json_extract(o.payload,'$.run_id'),'')) AS run_count,
                    count(nullif(json_extract(o.payload,'$.run_id'),'')) AS run_context_observations,
                    count(DISTINCT nullif(json_extract(o.payload,'$.job_id'),'')) AS job_count,
                    count(nullif(json_extract(o.payload,'$.job_id'),'')) AS job_context_observations,
                    sum(CASE WHEN json_extract(o.payload,'$.confidence')='reproduced' THEN 1 ELSE 0 END) AS reproduced_count,
                    sum(CASE WHEN json_extract(o.payload,'$.confidence')='observed' THEN 1 ELSE 0 END) AS observed_count,
                    min(o.created_at) AS first_seen,max(o.created_at) AS last_seen
                  FROM observations o JOIN memberships m ON m.observation_id=o.id
                    JOIN issues i ON i.id=m.issue_id {linked_join}
                  GROUP BY o.fingerprint HAVING count(*)>=?
                ), resolved AS (
                  SELECT o.fingerprint,max(a.seq) AS resolution_seq
                  FROM audit a JOIN memberships m ON m.issue_id=a.issue_id
                    JOIN observations o ON o.id=m.observation_id
                  WHERE a.action='resolve_result' AND a.actor_id='owner'
                  GROUP BY o.fingerprint
                ), summary AS (
                  SELECT g.*,a.id AS resolution_id,a.issue_id AS resolved_issue_id,a.created_at AS resolved_at,
                    json_extract(a.payload,'$.version') AS solution_version,
                    (SELECT count(*) FROM observations o WHERE o.fingerprint=g.fingerprint
                      AND o.created_at>a.created_at) AS after_resolution_reports,
                    (SELECT count(*) FROM observations o WHERE o.fingerprint=g.fingerprint
                      AND o.created_at>a.created_at AND json_extract(o.payload,'$.confidence')='reproduced') AS after_resolution_reproduced,
                    (SELECT count(*) FROM observations o JOIN memberships m ON m.observation_id=o.id
                      JOIN issues i ON i.id=m.issue_id {linked_join} WHERE o.fingerprint=g.fingerprint
                      AND o.created_at>a.created_at AND json_extract(o.payload,'$.confidence')='reproduced'
                      AND {open_predicate}) AS after_resolution_open_reproduced,
                    (SELECT max(o.created_at) FROM observations o WHERE o.fingerprint=g.fingerprint
                      AND o.created_at>a.created_at AND json_extract(o.payload,'$.confidence')='reproduced') AS latest_after_resolution_reproduced_at
                  FROM grouped g LEFT JOIN resolved r ON r.fingerprint=g.fingerprint
                    LEFT JOIN audit a ON a.seq=r.resolution_seq
                )
                SELECT * FROM summary
                ORDER BY (after_resolution_open_reproduced>0) DESC,open_issue_count DESC,linked_issue_count DESC,
                    (after_resolution_reproduced>0) DESC,actor_count DESC,observation_count DESC,last_seen DESC,fingerprint DESC
                LIMIT ? OFFSET ?
                """,(min_observations,limit,offset)).fetchall()
            groups=[]
            for row in rows:
                g=dict(row);fp=g["fingerprint"]
                latest=json.loads(conn.execute("SELECT payload FROM observations WHERE fingerprint=? ORDER BY created_at DESC,id DESC LIMIT 1",(fp,)).fetchone()[0])
                for name in ("title","category","component_id","operation_id","version","adapter_version","harness_version"):
                    g[name]=latest.get(name)
                g["unknown_confidence_count"]=g["observation_count"]-g["observed_count"]-g["reproduced_count"]
                g["issue_refs"]=[dict(r) for r in conn.execute(f"""SELECT m.issue_id,i.status FROM memberships m
                    JOIN observations o ON o.id=m.observation_id JOIN issues i ON i.id=m.issue_id {linked_join}
                    WHERE o.fingerprint=? GROUP BY m.issue_id,i.status
                    ORDER BY CASE WHEN {open_predicate} THEN 0
                      WHEN i.status IN ('LINKED','VERIFIED') OR (i.status='REOPENED' AND ({reopened_linked})) THEN 1 ELSE 2 END,
                      max(o.created_at) DESC,m.issue_id DESC LIMIT 12""",(fp,))]
                g["issue_ids"]=[r["issue_id"] for r in g["issue_refs"]]
                g["observation_ids"]=[r[0] for r in conn.execute("SELECT id FROM observations WHERE fingerprint=? ORDER BY created_at DESC,id DESC LIMIT 20",(fp,))]
                event={name:g.pop(name) for name in ("resolution_id","resolved_issue_id","resolved_at","solution_version")}
                g["last_resolution"]={**event,"symptom_coverage_inferred":False} if event["resolution_id"] else None
                g["candidate_only"]=True
                groups.append(g)
            return {"scope":self.scope,"total":total,"groups":groups}

    def get(self, issue, *, observation_limit=25, observation_offset=0,
            history_limit=50, history_offset=0, clarification_limit=20, clarification_offset=0,
            proposal_limit=25, proposal_offset=0, proposal_id=None, target_resolver=None):
        for limit,offset in ((observation_limit,observation_offset),(history_limit,history_offset),
                             (clarification_limit,clarification_offset),(proposal_limit,proposal_offset)):
            if type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or not 0<=offset<=1000000:
                raise ValueError("Invalid detail pagination")
        page={"observation_limit":observation_limit,"observation_offset":observation_offset,
              "history_limit":history_limit,"history_offset":history_offset,
              "clarification_limit":clarification_limit,"clarification_offset":clarification_offset,
              "proposal_limit":proposal_limit,"proposal_offset":proposal_offset}
        with self._connect() as conn:
            row=self._row(conn,issue)
            observation_total=conn.execute("SELECT count(*) FROM memberships WHERE issue_id=?",(issue,)).fetchone()[0]
            observations=[]
            for o in conn.execute("SELECT o.* FROM observations o JOIN memberships m ON m.observation_id=o.id WHERE m.issue_id=? ORDER BY o.rowid LIMIT ? OFFSET ?",(issue,observation_limit,observation_offset)):
                d=dict(o); d.update(json.loads(d.pop("payload")))
                d["clarification_total"]=conn.execute("SELECT count(*) FROM clarifications WHERE observation_id=?",(d["id"],)).fetchone()[0]
                d["clarifications"]=[dict(r) for r in conn.execute("SELECT * FROM clarifications WHERE observation_id=? ORDER BY rowid LIMIT ? OFFSET ?",(d["id"],clarification_limit,clarification_offset))]
                observations.append(d)
            history_total=conn.execute("SELECT count(*) FROM audit WHERE issue_id=? OR related_issue_id=?",(issue,issue)).fetchone()[0]
            history=[]
            for h in conn.execute("SELECT * FROM audit WHERE issue_id=? OR related_issue_id=? ORDER BY seq LIMIT ? OFFSET ?",(issue,issue,history_limit,history_offset)):
                d=dict(h); d["payload"]=json.loads(d["payload"]); history.append(d)
            similar=[r[0] for r in conn.execute("SELECT id FROM issues WHERE id<>? AND status<>'DUPLICATE' AND (fingerprint=? OR fingerprint IN (SELECT o.fingerprint FROM observations o JOIN memberships m ON m.observation_id=o.id WHERE m.issue_id=?)) ORDER BY first_seen LIMIT 20",(issue,row["fingerprint"],issue))]
            latest=approval=link=pending=selected_proposal=analysis_lease=verification=resolution=evaluation_plan=evaluation_proposal_id=comparison_attempt=None;proposal_history=[];proposal_total=0;evaluation_used_after_refs=[]
            if self._has_b(conn):
                latest=self._latest(conn,issue)
                raw=conn.execute("SELECT * FROM approvals WHERE issue_id=?",(issue,)).fetchone()
                if raw:
                    approval=dict(raw)
                    approval["current"]=bool(row["status"]=="APPROVED" and latest and latest["id"]==approval["proposal_id"]
                                             and row["revision"]==approval["issue_revision"])
                proposal_total=conn.execute("SELECT count(*) FROM proposals WHERE issue_id=?",(issue,)).fetchone()[0]
                proposal_history=[dict(r) for r in conn.execute("SELECT id,revision,issue_revision,actor_id,created_at FROM proposals WHERE issue_id=? ORDER BY seq DESC LIMIT ? OFFSET ?",(issue,proposal_limit,proposal_offset))]
                if proposal_id:
                    v=conn.execute("SELECT * FROM proposals WHERE issue_id=? AND id=?",(issue,proposal_id)).fetchone()
                    if not v:
                        raise ValueError("Proposal not found in this feedback issue")
                    selected_proposal=self._proposal_view(v)
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_leases'").fetchone():
                    v=conn.execute("SELECT actor_id,issue_revision,expires_at FROM analysis_leases WHERE issue_id=?",(issue,)).fetchone()
                    if v:
                        analysis_lease=dict(v);analysis_lease["active"]=v["expires_at"]>_analysis_now().isoformat()

                raw=self._linked(conn,issue)
                if raw:
                    link={k:raw[k] for k in ("project_id","task_id","proposal_id","created_at")}
                    link["status"]="unavailable";link["proof"]={"accepted":False,"token":None,"status":"unavailable","evidence_ids":[]}
                    try:
                        from .feedback_work import task_proof
                        target=None
                        if self.owner and target_resolver:
                            target=target_resolver(raw["project_id"])
                        elif self.scope==raw["project_id"] and str(self.root)==raw["target_root"]:
                            target=self
                        if target and target.scope==raw["project_id"] and str(target.root)==raw["target_root"] and (self.owner or target.scope==self.scope):
                            link["proof"]=task_proof(target,link["task_id"])
                            link["status"]=link["proof"]["status"]
                    except (ValueError,OSError):
                        pass
                    verification=self._last_action(conn,issue,"verify_result")
                    resolution=self._last_action(conn,issue,"resolve_result")
                    evaluation_proposal_id,evaluation_plan=self._linked_evaluation(conn,issue)
                    if evaluation_proposal_id:
                        evaluation_used_after_refs=[r[0] for r in conn.execute("""WITH attempts AS (
                            SELECT seq,payload FROM audit WHERE issue_id=? AND action='compare_result' AND json_extract(payload,'$.comparison.proposal_id')=?
                            ), refs AS (
                              SELECT seq,json_extract(payload,'$.comparison.after_ref') AS ref FROM attempts
                              UNION ALL SELECT seq,json_extract(payload,'$.comparison.guard_ref') AS ref FROM attempts
                            ) SELECT ref FROM refs WHERE ref IS NOT NULL AND ref<>'' GROUP BY ref ORDER BY max(seq) DESC LIMIT 100""",
                            (issue,evaluation_proposal_id))]
                    comparison_attempt=self._last_action(conn,issue,"compare_result")
                    token=link["proof"]["token"]
                    if resolution:
                        resolution["current"]=bool(row["status"]=="RESOLVED" and resolution["resolved_revision"]==row["revision"] and resolution["proof"]["token"]==token)
                    if verification:
                        verification["current"]=bool(verification["proof"]["token"]==token and (
                            row["status"]=="VERIFIED" and verification["verified_revision"]==row["revision"] or
                            resolution and resolution["current"] and resolution["verification_id"]==verification["id"]))
                        if verification["current"] and verification["evidence_refs"]:
                            try:
                                if not target or self._proof_refs(target,verification["evidence_refs"])!=verification["resource_versions"]:
                                    raise ValueError("Evidence changed")
                            except (OSError,ValueError):
                                verification["current"]=False
                                if resolution:
                                    resolution["current"]=False
                    if comparison_attempt:
                        comparison_attempt["current"]=bool(comparison_attempt["proof"]["token"]==token and (
                            row["status"] in ("LINKED","REOPENED") and comparison_attempt["comparison_revision"]==row["revision"] or
                            verification and verification["current"] and (verification.get("evaluation_comparison") or {}).get("comparison_id")==comparison_attempt["id"]))
                        if comparison_attempt["current"] and comparison_attempt["evidence_refs"]:
                            try:
                                if not target or self._proof_refs(target,comparison_attempt["evidence_refs"])!=comparison_attempt["resource_versions"]:
                                    raise ValueError("Comparison evidence changed")
                            except (OSError,ValueError):
                                comparison_attempt["current"]=False
                raw=self._pending(conn,issue)
                if raw:
                    pending={"status":"reserved"}
                    if self.owner:
                        pending.update(key=raw["request_key"],payload=json.loads(raw["payload"]),task_id=raw["task_id"],project_id=raw["project_id"])
            return {**row,"scope":self.scope,"observations":observations,"history":history,"similar_issue_ids":similar,
                    "observation_total":observation_total,"history_total":history_total,"page":page,
                    "latest_proposal":latest,"proposal_history":proposal_history,"proposal_total":proposal_total,"selected_proposal":selected_proposal,"analysis_lease":analysis_lease,"approval":approval,
                    "task_link":link,"pending_creation":pending,"verification":verification,"resolution":resolution,
                    "evaluation_plan":evaluation_plan,"evaluation_proposal_id":evaluation_proposal_id,"comparison_attempt":comparison_attempt,
                    "evaluation_used_after_refs":evaluation_used_after_refs}
