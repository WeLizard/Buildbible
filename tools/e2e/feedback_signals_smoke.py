"""Headless synthetic run-friction preview: no agent launches or report without owner submit."""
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
from studio_nav import open_project, open_tab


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
                run_id="r-20261223-080000-abcdef"
                folder=companion/"runs"/run_id; folder.mkdir(parents=True)
                run={"id":run_id,"runner":"claude_code","runner_title":"Fake Claude","agent":"alpha","kind":"task",
                     "target":"T1","item":"T1","title":"Synthetic run preview","note":"","allow_edits":False,
                     "status":"finished","status_text":"Done","started_at":"2026-12-23T07:00:00+00:00",
                     "finished_at":"2026-12-23T07:01:00+00:00","product":str(product),"seconds":60,
                     "max_turns":20,"max_seconds":60,"steps":6,"tools":3,"read_marks":True}
                (folder/"run.json").write_text(json.dumps(run),encoding="utf-8")
                events=[]
                for i in range(3):
                    events.extend([{"type":"assistant","message":{"content":[{"type":"tool_use","id":str(i),"name":"mcp__buildbible__agent_entry","input":{"private":"DO_NOT_COPY"}}]}},
                                   {"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":str(i),"is_error":True,"content":"DO_NOT_COPY"}]}}])
                (folder/"events.jsonl").write_text("".join(json.dumps(e)+"\n" for e in events),encoding="utf-8")
                stored={p.name:p.read_bytes() for p in folder.iterdir()}
                request_paths=[]
                page.on("request",lambda req:request_paths.append((req.method,urlsplit(req.url).path)))
                page.reload()
                open_project(page, pid)
                open_tab(page,"agents")
                page.get_by_role("button",name="Synthetic run preview",exact=False).first.click()
                expect(page.get_by_role("button",name="Что мешало агенту")).to_be_visible()
                assert not any(path.endswith("/feedback-signals") for _,path in request_paths)
                page.get_by_role("button",name="Что мешало агенту").click()
                expect(page.get_by_text("Инструмент «agent_entry» отказывал несколько раз подряд")).to_be_visible()
                expect(page.locator(".ag-feedback-signals")).to_contain_text("Запись запуска просмотрена целиком")
                expect(page.locator(".ag-feedback-signals")).not_to_contain_text("DO_NOT_COPY")
                assert not (companion/".buildbible"/"feedback.sqlite3").exists()
                page.get_by_role("button",name="Записать в Курилку").click()
                expect(page.locator("#fb-create-run")).to_have_value(run_id)
                expect(page.locator("#fb-create-context")).to_have_value("T1")
                expect(page.locator("#fb-create-operation")).to_have_value("agent_entry")
                if os.environ.get("BB_SIGNAL_PREFILL")=="1":
                    expect(page.locator("#fb-create-title")).to_have_value("Инструмент «agent_entry» отказывал несколько раз подряд")
                    expect(page.locator("#fb-create-actual")).to_have_value(__import__("re").compile("Агент 3 раз подряд получил отказ"))
                    expect(page.locator("#fb-create-category")).to_have_value("tool")
                    expect(page.locator("#fb-create-component")).to_have_value("buildbible_mcp")
                # Simulate the same visibility flag used by the public gateway; no external request.
                page.evaluate("document.documentElement.dataset.publicGateway='true'")
                open_project(page, pid)
                open_tab(page,"agents")
                page.get_by_role("button",name="Synthetic run preview",exact=False).first.click()
                expect(page.locator(".ag-conv-title")).to_have_text("Synthetic run preview")
                expect(page.get_by_role("button",name="Что мешало агенту")).to_have_count(0)
                page.evaluate("delete document.documentElement.dataset.publicGateway")
                assert not any(method=="POST" and path=="/api/feedback/observations" for method,path in request_paths)
                assert not (companion/".buildbible"/"feedback.sqlite3").exists()
                assert {p.name:p.read_bytes() for p in folder.iterdir() if p.name != 'seen.json'}==stored  # normal conversation read mark only
                assert before=={p.name:p.read_bytes() for p in product.iterdir()} and journal==read_events(companion)
                assert not errors and not external,(errors,external)
                print(json.dumps({"run_preview_on_demand":True,"private_payload_not_copied":True,"draft_context":True,"draft_prefill":os.environ.get("BB_SIGNAL_PREFILL")=="1","no_report_or_project_writes":True,"remote_visibility_guard":True,"no_external":True,"no_page_errors":True}))
                browser.close()
        finally:
            if server:server.should_exit=True
            if thread:thread.join(timeout=10)
            socket.socket.connect=real_connect
    return 0

if __name__=="__main__":raise SystemExit(main())
