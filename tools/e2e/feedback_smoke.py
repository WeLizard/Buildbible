"""Local synthetic headless feedback smoke; no AI, external network or real client configuration."""
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from buildbible.server.app import create_app
from buildbible.onboarding.feedback import FeedbackStore
from buildbible.onboarding.changes import read_events
from studio_nav import open_places


def main():
    for key in list(os.environ):
        if key.endswith("API_KEY"):
            os.environ.pop(key)
    external=[]; errors=[]; real_connect=socket.socket.connect
    with tempfile.TemporaryDirectory(prefix="bb-feedback-smoke-") as tmp:
        temp=Path(tmp)
        os.environ["BUILDBIBLE_AGENT_HOME"]=str(temp/"fake-home")
        os.environ["BUILDBIBLE_CLIENT_BIN_DIR"]=str(temp/"no-clients")
        os.environ["CODEX_HOME"]=str(temp/"fake-home/.codex")
        (temp/"no-clients").mkdir()
        product=temp/"product"; product.mkdir()
        (product/"TASKS.md").write_text("- [ ] **T1 First task.**\n",encoding="utf-8")
        (product/"AGENTS.md").write_text("Queue: TASKS.md\n",encoding="utf-8")
        before={p.name:p.read_bytes() for p in product.iterdir()}
        companion=temp/"companion"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1",0));port=probe.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        def local_only(sock,address):
            if sock.family in (socket.AF_INET,socket.AF_INET6) and address[0] not in ("127.0.0.1","::1"):
                external.append("server")
                raise OSError("external network disabled")
            return real_connect(sock,address)
        socket.socket.connect=local_only
        server=thread=None
        try:
            app=create_app(temp/"bb.db")
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning"))
            thread=threading.Thread(target=server.run,daemon=True);thread.start()
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            assert server.started
            with sync_playwright() as pw:
                args={"headless":True,"args":["--disable-background-networking","--no-first-run","--disable-sync","--disable-default-apps"]}
                if os.environ.get("BUILDBIBLE_CHROMIUM"):args["executable_path"]=os.environ["BUILDBIBLE_CHROMIUM"]
                browser=pw.chromium.launch(**args)
                context=browser.new_context(viewport={"width":1280,"height":920},service_workers="block")
                def only_local(route):
                    u=urlsplit(route.request.url)
                    if u.hostname=="127.0.0.1" and u.port==port:route.continue_()
                    else:external.append("browser:"+(u.hostname or "unknown"));route.abort()
                context.route("**/*",only_local)
                page=context.new_page();page.set_default_timeout(10000)
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(base+"/auth/bootstrap?code="+app.state.session_mgr.issue_bootstrap_code())
                response=context.request.post(base+"/api/connected",headers={"Origin":base},data={"product":str(product),"companion":str(companion)})
                assert response.ok,response.text()
                pid=response.json()["project_id"]; sc="project:"+pid
                journal=read_events(companion)
                body={"category":"ux","title":"Choice unavailable","actual":"No expected choice <img src=x onerror=alert(1)>","component_id":"bridge","version":"1"}
                a=FeedbackStore.project(companion,"agent:alpha").report("seed",body)
                b=FeedbackStore.project(companion,"agent:beta").report("seed",body)
                page.reload()
                page.locator('.nav-item[data-view="feedback"]').click()
                expect(page.locator("#feedback-body")).to_be_visible()
                page.locator("#fb-scope").select_option(sc)
                expect(page.locator(".fb-card")).to_have_count(2)
                expect(page.locator("#fb-summary")).not_to_contain_text("null")
                if os.environ.get("BB_FEEDBACK_SMOKE_RECUR")=="1":
                    page.locator("#fb-recurrences > summary").click()
                    expect(page.locator(".fb-rec-card")).to_have_count(1)
                    expect(page.locator(".fb-rec-card")).to_contain_text("Сообщений: 2")
                    expect(page.locator(".fb-rec-card")).to_contain_text("от разных авторов: 2")
                    expect(page.locator(".fb-rec-card")).to_contain_text("жалоб: 2")
                    expect(page.locator(".fb-rec-card")).to_contain_text("не закрыто: 2")
                    expect(page.locator("#fb-recurrence-body")).not_to_contain_text("null")
                    page.locator("#fb-recurrences > summary").click()

                page.locator("#fb-report > summary").click()
                page.locator("#fb-create-title").fill("Owner observation")
                page.locator("#fb-create-actual").fill("Manual feedback without LLM")
                page.locator("#fb-create-submit").click()
                expect(page.locator(".fb-card")).to_have_count(3)
                # Simulate the server saving a report but the browser losing the response.
                # Reload the page, enter the same draft, and retry with the persisted receipt.
                posted=[]
                def lose_response(route):
                    reply=route.fetch()
                    assert reply.status==201
                    posted.append(reply.json())
                    route.abort("failed")
                page.route("**/api/feedback/observations",lose_response)
                page.locator("#fb-create-title").fill("Retry observation")
                page.locator("#fb-create-actual").fill("Same payload")
                page.locator("#fb-create-submit").click()
                expect(page.locator("#fb-create-submit")).to_be_enabled()
                assert len(posted)==1
                page.unroute("**/api/feedback/observations",lose_response)
                # Another text right after that is stopped once: the first one may have been written.
                sent=[]
                page.on("request",lambda r:sent.append(r.url) if r.method=="POST" and r.url.endswith("/api/feedback/observations") else None)
                page.locator("#fb-create-actual").fill("Another payload")
                page.locator("#fb-create-submit").click()
                expect(page.locator("#fb-create-notice")).to_contain_text("могла записаться")
                assert not sent
                expect(page.locator(".fb-card")).to_have_count(4)  # the list says that it was
                # What is typed and not sent waits while he looks elsewhere.
                open_places(page)
                page.locator('.nav-item[data-view="feedback"]').click()
                expect(page.locator("#fb-create-actual")).to_have_value("Another payload")
                expect(page.locator("#fb-create-title")).to_have_value("Retry observation")
                page.reload()
                page.locator('.nav-item[data-view="feedback"]').click()
                page.locator("#fb-scope").select_option(sc)
                expect(page.locator(".fb-card")).to_have_count(4)
                page.locator("#fb-report > summary").click()
                page.locator("#fb-create-title").fill("Retry observation")
                page.locator("#fb-create-actual").fill("Same payload")
                page.locator("#fb-create-submit").click()
                expect(page.locator("#fb-create-notice")).to_have_text("Записано")
                expect(page.locator("#fb-create-notice")).to_have_attribute("title","Код сообщения: "+posted[0]["observation_id"])
                expect(page.locator(".fb-card")).to_have_count(4)
                page.locator(f'.fb-card[data-issue="{a["issue_id"]}"]').click()
                expect(page.locator("#fb-detail")).to_contain_text("<img src=x onerror=alert(1)>")
                assert page.locator("#fb-detail img").count()==0
                page.locator("#fb-decision-action").select_option("merge")
                page.locator("#fb-merge-source").select_option(b["issue_id"])
                page.locator("#fb-decision-reason").fill("Verified same cause")
                page.locator("#fb-decision-submit").click()
                expect(page.locator("#fb-detail .fb-observation")).to_have_count(2)
                page.locator("#fb-decision-action").select_option("split")
                page.locator(f'#fb-detail input[data-observation="{b["observation_id"]}"]').check()
                page.locator("#fb-decision-reason").fill("Different version")
                page.locator("#fb-decision-submit").click()
                expect(page.locator("#fb-detail .fb-observation")).to_have_count(1)
                page.locator("#fb-decision-action").select_option("triage")
                page.locator("#fb-decision-reason").fill("Investigate")
                page.locator("#fb-decision-submit").click()
                expect(page.locator("#fb-detail")).to_contain_text("Разбираемся")
                page.locator(".fb-clarification-text").fill("More exact steps")
                page.locator(".fb-clarification-submit").click()
                expect(page.locator("#fb-detail")).to_contain_text("More exact steps")
                rows=FeedbackStore.project(companion,"owner",owner=True).list()
                assert rows["total"]==5 and rows["observations"]==4
                assert read_events(companion)==journal
                if os.environ.get("BB_FEEDBACK_SMOKE_B")=="1":
                    page.locator("#fb-proposal-form summary").click()
                    page.locator("#fb-propose-facts").fill("Reproduced hidden control")
                    page.locator("#fb-propose-hypotheses").fill("Layout may obscure the action")
                    page.locator("#fb-propose-reproduction").select_option("reproduced")
                    page.locator("#fb-propose-change").fill("Keep the control visible")
                    page.locator("#fb-propose-scope").fill("Only UI and its tests")
                    page.locator("#fb-propose-criteria").fill("Independent reproduction passes")
                    if os.environ.get("BB_FEEDBACK_SMOKE_AUTHORITY")=="1":
                        page.locator("#fb-propose-target-kind").select_option("tool")
                        page.locator("#fb-propose-target-reference").fill("tool_help:fixture <literal>")
                        page.locator("#fb-propose-evidence-confidence").select_option("reproduction")

                    if os.environ.get("BB_FEEDBACK_SMOKE_EVALUATION")=="1":
                        page.locator("#fb-evaluation-enable").check()
                        page.locator("#fb-evaluation-case").fill("fixture-case")
                        page.locator("#fb-evaluation-conditions-id").fill("fixture-conditions-v1")
                        page.locator("#fb-evaluation-conditions").fill("Same fixture, same manual action")
                        page.locator("#fb-evaluation-baseline-ref").fill("baseline-fixture-run")
                        page.locator("#fb-evaluation-baseline-exposure").select_option("exercised")
                        page.locator("#fb-evaluation-baseline-signal").select_option("present")
                        page.locator("#fb-evaluation-measure").fill("Control disappearance")
                        page.locator("#fb-evaluation-success-target").select_option("absent")
                        page.locator("#fb-evaluation-guard").fill("Ordinary next action remains accessible")
                    page.locator("#fb-propose-submit").click()
                    expect(page.locator("#fb-proposal-current")).to_contain_text("Предложение")
                    if os.environ.get("BB_FEEDBACK_SMOKE_AUTHORITY")=="1":
                        expect(page.locator("#fb-proposal-current")).to_contain_text("tool_help:fixture <literal>")
                        expect(page.locator("#fb-proposal-current")).to_contain_text("Что при этом можно менять")
                        expect(page.locator("#fb-proposal-current")).to_contain_text("Удалось повторить")

                    assert read_events(companion)==journal
                    page.locator("#fb-approve-reason").fill("Reviewed exact scope")
                    page.locator("#fb-approve-submit").click()
                    expect(page.locator("#fb-create-task-submit")).to_be_visible()
                    assert read_events(companion)==journal
                    page.locator("#fb-create-task-reason").fill("Append accepted improvement")
                    page.locator("#fb-create-task-submit").click()
                    expect(page.locator("#fb-task-link")).to_contain_text("fb-")
                    made=[e for e in read_events(companion) if e["kind"]=="create"]
                    assert len(made)==1
                    # The task says what is wrong in its first line, its codes stand last; one press leads to it and back.
                    assert made[0]["text"].split("\n")[0]==body["title"] and "Из Курилки: жалоба fi-" in made[0]["text"].split("\n")[-1],made[0]["text"]
                    linked=page.locator(".fb-card.fb-selected").get_attribute("data-issue")
                    page.locator("#fb-task-link").get_by_role("button",name="Открыть задачу").click()
                    expect(page.locator(".cx-task")).to_contain_text(body["title"])
                    if out_dir:=os.environ.get("BB_FEEDBACK_SMOKE_OUTPUT"):
                        Path(out_dir).mkdir(parents=True,exist_ok=True);page.screenshot(path=str(Path(out_dir)/"feedback-task.png"))
                    page.locator('.nav-item[data-view="feedback"]').click()
                    page.locator(f'.fb-card[data-issue="{linked}"]').click()
                    expect(page.locator("#fb-task-link")).to_contain_text("fb-")
                    if os.environ.get("BB_FEEDBACK_SMOKE_EVALUATION")=="1":
                        issue=page.locator(".fb-card.fb-selected").get_attribute("data-issue")
                        task_created=[e for e in read_events(companion) if e["kind"]=="create"][0]["target"]
                        def accepted_post(route,payload):
                            r=context.request.post(base+f"/api/connected/{pid}/"+route,headers={"Origin":base},data=payload)
                            assert r.ok,r.text()
                            return r.json()
                        for action,text in (("take","Synthetic comparison work"),("evidence","No opportunity in first manual fixture"),("evidence","Second: no complaint but ordinary next action inaccessible"),("evidence","Third independent fixture exercised and next action accessible")):
                            accepted_post("manual-work",{"task":task_created,"action":action,"text":text})
                        submitted=accepted_post("manual-work",{"task":task_created,"action":"result","text":"Manual fixture submitted"})
                        accepted_post("events",{"kind":"accept","target":task_created,"text":"Owner accepted ordinary fixture","ref":submitted["id"]})
                        ordinary=read_events(companion)
                        owner=FeedbackStore.project(companion,"owner",owner=True)
                        page.locator(f'.fb-card[data-issue="{issue}"]').click()
                        proof=owner.get(issue)["task_link"]["proof"]
                        expect(page.locator("#fb-verify-submit")).to_be_visible()
                        def compare(ref,exposure,guard):
                            page.locator("#fb-verify-version").fill("v2-fixture")
                            page.locator("#fb-verify-before").fill("Control disappeared")
                            page.locator("#fb-verify-after").fill("No observed disappearance")
                            page.locator("#fb-verify-reason").fill("Owner records manual comparison")
                            page.locator("#fb-compare-conditions").select_option("same")
                            page.locator("#fb-compare-after-ref").fill(ref)
                            page.locator("#fb-compare-exposure").select_option(exposure)
                            page.locator("#fb-compare-signal").select_option("absent")
                            page.locator("#fb-compare-note").fill("Synthetic independent evidence")
                            page.locator("#fb-compare-guard").select_option(guard)
                            page.locator("#fb-compare-guard-ref").fill(ref if guard!="unknown" else "")
                            page.locator("#fb-compare-guard-note").fill("Synthetic ordinary next action guard")
                            page.locator("#fb-verify-submit").click()
                        compare(proof["evidence_ids"][0],"not_exercised","unknown")
                        expect(page.locator("#fb-comparison-attempt")).to_contain_text("данных мало")
                        expect(page.locator("#fb-resolve-submit")).to_have_count(0)
                        assert owner.get(issue)["status"]=="LINKED"
                        compare(proof["evidence_ids"][1],"exercised","failed")
                        expect(page.locator("#fb-comparison-attempt")).to_contain_text("Исправление сломало другое")
                        expect(page.locator("#fb-resolve-submit")).to_have_count(0)
                        assert owner.get(issue)["status"]=="LINKED"
                        compare(proof["evidence_ids"][2],"exercised","passed")
                        expect(page.locator("#fb-comparison-attempt")).to_contain_text("Помехи больше нет")
                        expect(page.locator("#fb-resolve-submit")).to_be_visible()
                        page.locator("#fb-resolve-instruction").fill("Use reviewed fixture")
                        page.locator("#fb-resolve-reason").fill("Separate owner decision")
                        page.locator("#fb-resolve-submit").click()
                        expect(page.locator("#fb-resolution")).to_contain_text("Use reviewed fixture")
                        assert owner.get(issue)["status"]=="RESOLVED" and read_events(companion)==ordinary

                    # Link another card to the existing first ordinary task, not a second create.
                    page.locator(f'.fb-card[data-issue="{a["issue_id"]}"]').click()
                    page.locator("#fb-link-form summary").click()
                    task=FeedbackStore.project(companion,"owner",owner=True).task_candidates()["tasks"][0]["id"]
                    page.locator("#fb-link-task").select_option(task)
                    page.locator("#fb-link-reason").fill("Existing task covers this")
                    page.locator("#fb-link-submit").click()
                    expect(page.locator("#fb-task-link")).to_contain_text(task)
                    assert len([e for e in read_events(companion) if e["kind"]=="create"])==1
                    if os.environ.get("BB_FEEDBACK_SMOKE_C")=="1":
                        # Only the existing owner task route provides ordinary acceptance.
                        def task_post(route,payload):
                            r=context.request.post(base+f"/api/connected/{pid}/"+route,headers={"Origin":base},data=payload)
                            assert r.ok,r.text()
                            return r.json()
                        for action,text in (("take","Manual fixture work"),("evidence","Manual before/after inspection")):
                            task_post("manual-work",{"task":task,"action":action,"text":text})
                        submitted=task_post("manual-work",{"task":task,"action":"result","text":"Manual fixture result"})
                        task_post("events",{"kind":"accept","target":task,"text":"Owner accepted manual fixture","ref":submitted["id"]})
                        after_accept=read_events(companion)
                        page.locator(f'.fb-card[data-issue="{a["issue_id"]}"]').click()
                        expect(page.locator("#fb-verify-submit")).to_be_visible()
                        page.locator("#fb-verify-version").fill("Synthetic C fixture")
                        page.locator("#fb-verify-before").fill("Control was hidden")
                        page.locator("#fb-verify-after").fill("Manual inspection: control visible")
                        page.locator("#fb-verify-reason").fill("Review current accepted result")
                        page.locator("#fb-verify-submit").click()
                        expect(page.locator("#fb-verification")).to_be_visible()
                        page.locator("#fb-resolve-instruction").fill("Use the reviewed workflow")
                        page.locator("#fb-resolve-reason").fill("Owner records verified solution")
                        page.locator("#fb-resolve-submit").click()
                        expect(page.locator("#fb-resolution")).to_contain_text("Use the reviewed workflow")
                        assert read_events(companion)==after_accept
                        out_dir=os.environ.get("BB_FEEDBACK_SMOKE_OUTPUT")
                        if out_dir:
                            d=Path(out_dir);d.mkdir(parents=True,exist_ok=True)
                            page.locator("#fb-resolution").scroll_into_view_if_needed()
                            page.screenshot(path=str(d/"feedback-resolved-synthetic.png"))
                        task_post("events",{"kind":"return","target":task,"text":"Owner requests further examination","ref":submitted["id"]})
                        page.locator(f'.fb-card[data-issue="{a["issue_id"]}"]').click()
                        expect(page.locator("#fb-resolution")).to_contain_text("в прошлый раз")
                        page.locator("#fb-reopen-reason").fill("Fixture repeated problem")
                        page.locator("#fb-reopen-submit").click()
                        expect(page.locator("#fb-reopen-submit")).to_have_count(0)
                        assert len([e for e in read_events(companion) if e["kind"]=="create"])==1
                if os.environ.get("BB_FEEDBACK_SMOKE_NATIVE")=="1":
                    # Independent native owner UI path, including lost success response.
                    from buildbible.storage.tasks_store import TasksStore
                    native=temp/"native-project"
                    native_pid="native-pilot"
                    r=context.request.post(base+"/api/projects",headers={"Origin":base},data={"id":native_pid,"name":"Native fixture","root_path":str(native),"kind":"code","kits":["code_app"]})
                    assert r.ok,r.text()
                    native_store=TasksStore(str(native))
                    original=[t.id for t in native_store.load_tasks(native_pid)]
                    page.reload()
                    page.locator('.nav-item[data-view="feedback"]').click()
                    expect(page.locator('#fb-scope option[value="project:native-pilot"]')).to_have_count(1)
                    page.locator('#fb-scope').select_option("project:"+native_pid)
                    page.locator("#fb-report > summary").click()
                    page.locator("#fb-create-title").fill("Native task reservation")
                    page.locator("#fb-create-actual").fill("Need a verifiable ordinary native task")
                    page.locator("#fb-create-submit").click()
                    expect(page.locator(".fb-card")).to_have_count(1)
                    page.locator("#fb-proposal-form summary").click()
                    page.locator("#fb-propose-facts").fill("Reproduced queue creation problem")
                    page.locator("#fb-propose-hypotheses").fill("Lost response may retry")
                    page.locator("#fb-propose-reproduction").select_option("reproduced")
                    page.locator("#fb-propose-change").fill("Create exactly one native task")
                    page.locator("#fb-propose-scope").fill("Native queue and regression only")
                    page.locator("#fb-propose-criteria").fill("One task after retry")
                    page.locator("#fb-propose-submit").click()
                    expect(page.locator("#fb-proposal-current")).to_contain_text("Предложение")
                    page.locator("#fb-approve-reason").fill("Owner approves exact proposal")
                    page.locator("#fb-approve-submit").click()
                    expect(page.locator("#fb-create-task-submit")).to_be_visible()
                    assert [t.id for t in native_store.load_tasks(native_pid)]==original
                    page.locator("#fb-create-task-reason").fill("Authorized native queue improvement")
                    lost=[]
                    def lose_native_response(route):
                        reply=route.fetch()
                        assert reply.ok,reply.text()
                        lost.append(reply.json())
                        route.abort("failed")
                    page.route("**/api/feedback/issues/*/create-task",lose_native_response)
                    page.locator("#fb-create-task-submit").click()
                    for _ in range(50):
                        if lost:break
                        page.wait_for_timeout(100)
                    assert len(lost)==1
                    page.unroute("**/api/feedback/issues/*/create-task",lose_native_response)
                    expect(page.locator("#fb-create-task-submit")).to_be_enabled()
                    page.locator("#fb-create-task-submit").click()
                    expect(page.locator("#fb-task-link")).to_contain_text(lost[0]["task_id"])
                    after=native_store.load_tasks(native_pid)
                    assert [t.id for t in after]==original+[lost[0]["task_id"]]
                    created=after[-1]
                    assert created.status.value=="backlog" and created.assigned_actor_id is None
                    assert (native/"TASKS.md").read_text(encoding="utf-8").count("<!-- id:"+created.id+" -->")==1
                    assert len([e for e in read_events(companion) if e["kind"]=="create"])==1
                if os.environ.get("BB_FEEDBACK_SMOKE_DUTY")=="1":
                    from buildbible.onboarding import duty
                    # Import a synthetic preference with ordinary duty disabled.
                    # Production owner API must not enable an unverified adapter.
                    duty.set_settings(companion,{"feedback_review_daily":True})
                    refused=context.request.put(base+f"/api/connected/{pid}/duty/settings",headers={"Origin":base},data={"feedback_review_daily":True})
                    assert refused.status==409
                    page.evaluate("""pid=>{const box=document.createElement('div');box.id='duty-fixture';box.append(window.BBDuty.view(pid).node);document.getElementById('view-feedback').append(box);}""",pid)
                    panel=page.locator("#duty-fixture")
                    expect(panel).to_contain_text("сам по расписанию агент пока не разбирает")
                    panel.get_by_role("button",name="Убрать разбор жалоб из расписания").click()
                    expect(panel.get_by_role("button",name="Убрать разбор жалоб из расписания")).to_have_count(0)
                    assert not duty.settings(companion)["feedback_review_daily"]
                    assert not duty.inbox(companion)
                    page.locator("#duty-fixture").evaluate("el=>el.remove()")
                if os.environ.get("BB_FEEDBACK_SMOKE_EVALUATION")=="1":
                    own=FeedbackStore.project(companion,"owner",owner=True)
                    draft=own.report("unknown-baseline-draft",{"category":"bug","title":"Fixture baseline unknown","actual":"Scenario not exercised"})
                    draft_plan={"case_id":"unknown-case","conditions_id":"fixture","conditions":"Same fixture",
                                "baseline_observation_id":draft["observation_id"],"baseline_ref":"unknown-baseline",
                                "baseline_exposure":"unknown","baseline_signal":"unknown","measure":"Control","success_target":"absent","guard_success_criterion":"Normal next action remains accessible"}
                    own.propose(draft["issue_id"],"draft-plan",{"expected_revision":1,"source_observation_ids":[draft["observation_id"]],
                                "hypotheses":"Need baseline","reproduction":"unknown","proposed_change":"Review","write_scope":"Fixture","acceptance_criteria":"Check first","evaluation_plan":draft_plan})
                    page.reload()
                    page.locator('.nav-item[data-view="feedback"]').click()
                    page.locator("#fb-scope").select_option(sc)
                    page.locator(f'.fb-card[data-issue="{draft["issue_id"]}"]').click()
                    expect(page.locator("#fb-proposal-current")).to_contain_text("Одобрить пока нельзя")
                    expect(page.locator("#fb-approve-submit")).to_have_count(0)
                    assert own.get(draft["issue_id"])["status"]=="PROPOSED"
                if os.environ.get("BB_FEEDBACK_SMOKE_RECUR")=="1":
                    owner=FeedbackStore.project(companion,"owner",owner=True)
                    before_prefill=owner.list()["observations"]
                    page.evaluate("""pid=>window.BBFeedback.open(pid,{title:"Failure draft",actual:"No action <img src=x onerror=alert(1)>",category:"tool",component_id:"bridge",run_id:"run-fixture",task_id:"T1",operation_id:"op-fixture"})""",pid)
                    expect(page.locator("#fb-create-title")).to_have_value("Failure draft")
                    expect(page.locator("#fb-create-actual")).to_have_value("No action <img src=x onerror=alert(1)>")
                    expect(page.locator("#fb-create-category")).to_have_value("tool")
                    expect(page.locator("#fb-create-component")).to_have_value("bridge")
                    expect(page.locator("#fb-create-run")).to_have_value("run-fixture")
                    expect(page.locator("#fb-create-context")).to_have_value("T1")
                    expect(page.locator("#fb-create-operation")).to_have_value("op-fixture")
                    assert owner.list()["observations"]==before_prefill
                    assert page.locator("#fb-create img").count()==0
                assert {p.name:p.read_bytes() for p in product.iterdir()}==before
                assert not external and not errors,(external,errors)
                result={"owner_ui":True,"create":True,"merge_split":True,"triage_clarify":True,
                        "lost_response_retry_after_reload":True,"no_html_injection":True,"no_external":True,"no_page_error":True,
                        "product_unchanged":True,"queue_unchanged_without_owner_create":True}
                if os.environ.get("BB_FEEDBACK_SMOKE_B")=="1":
                    result.update(proposal_owner_approval=True,create_one_ordinary_task=True,link_existing_without_create=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_NATIVE")=="1":
                    result.update(native_ui_owner_create_once_after_lost_response=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_C")=="1":
                    result.update(explicit_resolution_after_ordinary_acceptance=True,ordinary_return_invalidates_resolution=True,owner_reopen_preserves_history=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_DUTY")=="1":
                    result.update(duty_adapter_unavailable_visible_and_compromise_free_disable=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_RECUR")=="1":
                    result.update(exact_recurrence_panel=True,run_context_prefill_never_sends=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_AUTHORITY")=="1":
                    result.update(structured_proposal_target_and_confidence=True)
                if os.environ.get("BB_FEEDBACK_SMOKE_EVALUATION")=="1":
                    result.update(inconclusive_not_verified=True,silent_regression_not_verified=True,independent_comparison_then_explicit_owner_resolution=True,unestablished_baseline_draft_not_approvable=True)
                out=os.environ.get("BB_FEEDBACK_SMOKE_OUTPUT")
                if out:
                    directory=Path(out)
                    directory.mkdir(parents=True,exist_ok=True)
                    page.locator("#view-feedback").evaluate("el => el.scrollTop = 0")
                    page.screenshot(path=str(directory/"feedback-top-synthetic.png"))
                    page.locator("#fb-detail").scroll_into_view_if_needed()
                    page.screenshot(path=str(directory/"feedback-synthetic.png"))
                    (directory/"feedback-smoke.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
                print(json.dumps(result))
                browser.close()
        finally:
            if server:server.should_exit=True
            if thread:thread.join(timeout=10)
            socket.socket.connect=real_connect


if __name__=="__main__":
    main()
