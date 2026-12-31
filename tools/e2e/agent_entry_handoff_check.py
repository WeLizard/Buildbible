"""Headless local Studio smoke for task claim handoff.

Synthetic product and browser profile only; no external model, no real client
configuration and no live Studio. Set BUILDBIBLE_CHROMIUM to an installed browser.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from buildbible.server.app import create_app
from buildbible.onboarding import work, changes
from buildbible.onboarding.claims import save_checkpoint
from studio_nav import open_project, open_tab, open_task


def main():
    for key in list(os.environ):
        if key.endswith("API_KEY"):
            os.environ.pop(key)
    errors, external = [], []
    real_connect = socket.socket.connect
    with tempfile.TemporaryDirectory(prefix="bb-claim-e2e-") as tmp:
        temp = Path(tmp)
        os.environ["BUILDBIBLE_AGENT_HOME"] = str(temp / "fake-home")
        os.environ["BUILDBIBLE_CLIENT_BIN_DIR"] = str(temp / "no-clients")
        os.environ["CODEX_HOME"] = str(temp / "fake-home" / ".codex")
        (temp / "no-clients").mkdir()
        product = temp / "product"
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 First task.**\n- [ ] **T2 Recovery.**\n- [ ] **T3 Taken away.**\n- [ ] **BB-AGENT-ENTRY-RESUME Old title.** Old detail.\n", encoding="utf-8")
        (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
        (product / "questions.json").write_text(json.dumps([{"id":"q1","title":"Test owner question","status":"open"}]), encoding="utf-8")
        before_files = {p.name: p.read_bytes() for p in product.iterdir()}
        companion = temp / "companion"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base = f"http://127.0.0.1:{port}"

        def local_only(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
                external.append("server")
                raise OSError("external network disabled in isolated smoke")
            return real_connect(sock, address)

        socket.socket.connect = local_only
        server = thread = None
        try:
            app = create_app(temp / "bb.db")
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started
            with sync_playwright() as pw:
                args = {"headless": True, "args": ["--disable-background-networking", "--no-first-run",
                                                  "--disable-sync", "--disable-default-apps"]}
                if os.environ.get("BUILDBIBLE_CHROMIUM"):
                    args["executable_path"] = os.environ["BUILDBIBLE_CHROMIUM"]
                browser = pw.chromium.launch(**args)
                context = browser.new_context(viewport={"width": 1440, "height": 1000}, service_workers="block")

                def only_local(route):
                    url = urlsplit(route.request.url)
                    if url.hostname == "127.0.0.1" and url.port == port:
                        route.continue_()
                    else:
                        external.append("browser:" + (url.hostname or "unknown"))
                        route.abort()

                context.route("**/*", only_local)
                page = context.new_page()
                page.set_default_timeout(12000)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
                response = context.request.post(base + "/api/connected", headers={"Origin": base}, data={
                    "product": str(product), "companion": str(companion)})
                assert response.ok, response.text()
                pid = response.json()["project_id"]
                api = base + "/api/connected/" + pid
                def claim(task):
                    return context.request.get(api).json()["work"][task]["claim"]
                def show_task(task="T1"):
                    page.reload()
                    open_project(page, pid)
                    open_task(page, task)
                    return page.locator(f'.cx-task[data-task-id="{task}"]')
                def soft_refresh():
                    page.evaluate("document.dispatchEvent(new Event('bb:soft-refresh'))")
                    page.wait_for_timeout(800)
                # Owner configures a file scope through the actual Tools UI;
                # draft survives a background refresh, and only explicit save
                # changes state. All files remain in the synthetic product.
                page.reload()
                open_project(page, pid, "tools")
                scope_box = page.locator(f'[data-evidence-scope="{pid}"]')
                expect(scope_box.locator('[data-scope-status="not_configured"]')).to_be_visible(timeout=12000)
                scope_box.locator('[data-act="scope-edit"]').click()
                scope_box.locator('[data-scope-inputs]').fill("TASKS.md\nAGENTS.md")
                soft_refresh()
                expect(scope_box.locator('[data-scope-inputs]')).to_have_value("TASKS.md\nAGENTS.md")
                scope_box.locator('[data-scope-budget]').fill("8")
                scope_box.locator('[data-act="scope-save"]').click()
                expect(scope_box.locator('[data-scope-status="configured"]')).to_be_visible(timeout=10000)
                configured = context.request.get(api + "/evidence-scope").json()
                assert configured["inputs"] == ["AGENTS.md", "TASKS.md"] and configured["max_total_bytes"] == 8 * 1024 * 1024
                scope_box.locator('[data-act="scope-clear"]').click()
                expect(scope_box.locator('[data-scope-status="not_configured"]')).to_be_visible(timeout=10000)
                assert context.request.get(api + "/evidence-scope").json()["status"] == "not_configured"
                # The read-only scope card is visible on the remembered Tools
                # tab while registers arrive. It is not an open editor and must
                # not keep the Questions tab hidden forever.
                page.add_init_script("""
                  const original = window.fetch;
                  window.fetch = async (...args) => {
                    if (String(args[0]).endsWith('/registers'))
                      await new Promise(resolve => setTimeout(resolve, 2000));
                    return original(...args);
                  };
                """)
                page.reload()
                open_project(page, pid, "tools")
                expect(scope_box.locator('[data-scope-status="not_configured"]')).to_be_visible(timeout=12000)
                page.wait_for_timeout(2500)
                open_tab(page, "questions")
                task = show_task()
                task.get_by_role("button", name="Делаю сам", exact=True).click()
                expect(task.get_by_role("button", name="Записать, на чём остановились", exact=True)).to_be_visible()
                a = claim("T1")
                task.get_by_role("button", name="Записать, на чём остановились", exact=True).click()
                task.get_by_label("Что уже сделано").fill("saved by owner")
                task.get_by_label("Что делать дальше").fill("next test")
                task.get_by_label("Где это лежит: файл, папка или ссылка").fill("rev-owner")
                task.get_by_role("button", name="Сохранить запись", exact=True).click()
                expect(task).to_contain_text("next test")
                cp = claim("T1")["checkpoint"]
                assert cp["claim_id"] == a["claim_id"] and a["holder"] == "owner"
                task.get_by_role("button", name="Передать другому", exact=True).click()
                task.get_by_label("Кому: имя агента или «я»").fill("beta")
                # A background notification must not destroy an open handoff form.
                soft_refresh()
                expect(task.get_by_label("Кому: имя агента или «я»")).to_have_value("beta")
                task.get_by_label("Почему передаёте").fill("owner-approved")
                task.get_by_role("button", name="Передать", exact=True).click()
                expect(task).to_contain_text("На чём остановился прежний исполнитель")
                expect(task.get_by_role("button", name="Делаю сам", exact=True)).to_have_count(0)
                b = claim("T1")
                assert b["holder"] == "agent:beta" and b["resume_from"]["id"] == cp["id"]
                save_checkpoint(companion, "agent:beta", "T1", b["claim_id"], "manual review", "beta saved", "rev-beta")
                task = show_task()
                # A delayed same-project reopen may arrive from the navigation
                # layer while the owner already sees the current task.
                page.evaluate("""pid => {
                  const original = window.fetch;
                  window.fetch = async (...args) => {
                    if (String(args[0]) === '/api/connected/' + encodeURIComponent(pid)) {
                      window.fetch = original;
                      await new Promise(resolve => setTimeout(resolve, 1800));
                    }
                    return original.apply(window,args);
                  };
                  document.dispatchEvent(new CustomEvent('bb:open-project', {detail: pid}));
                }""", pid)
                task.get_by_role("button", name="Передать другому", exact=True).click()
                task.get_by_label("Кому: имя агента или «я»").fill("я")
                task.get_by_label("Почему передаёте").fill("manual review")
                page.wait_for_timeout(2300)
                expect(task.get_by_label("Почему передаёте")).to_have_value("manual review")
                # A failed background reopen must not replace the draft with
                # an error page either. Only the next explicit submit may clear it.
                page.evaluate("""pid => {
                  const original=window.fetch;
                  window.fetch=async (...args)=>{
                    if(String(args[0])==='/api/connected/'+encodeURIComponent(pid)){
                      window.fetch=original;
                      await new Promise(resolve=>setTimeout(resolve,300));
                      throw new Error('synthetic interrupted refresh');
                    }
                    return original.apply(window,args);
                  };
                  document.dispatchEvent(new CustomEvent('bb:open-project',{detail:pid}));
                }""",pid)
                page.wait_for_timeout(800)
                expect(task.get_by_label("Почему передаёте")).to_have_value("manual review")
                task.get_by_role("button", name="Передать", exact=True).click()
                expect(task.get_by_role("button", name="Записать, на чём остановились", exact=True)).to_be_visible()
                owner2 = claim("T1")
                assert owner2["holder"] == "owner"
                task.get_by_role("button", name="Сдать с описанием", exact=True).click()
                task.get_by_label("Описание ручной работы").fill("verified result")
                task.get_by_role("button", name="Сдать мой результат", exact=True).click()
                expect(task).to_contain_text("verified result")
                state = context.request.get(api).json()["work"]["T1"]
                assert state["result"]["claim_id"] == owner2["claim_id"]
                decision = task.get_by_role("group", name="Решение по задаче")
                decision.locator("textarea").fill("accepted")
                decision.get_by_role("checkbox").uncheck()
                decision.get_by_role("button", name="Принять", exact=True).click()
                expect(task).to_contain_text("Вы приняли")
                assert claim("T1")["status"] == "accepted"
                accepted_result = claim("T1")["result_id"]
                task.get_by_role("button", name="Вернуть на доработку", exact=True).click()
                task.get_by_label("Замечание").fill("New owner requirement")
                assert claim("T1")["status"] == "accepted"
                soft_refresh()
                expect(task.get_by_label("Замечание")).to_have_value("New owner requirement")
                expect(decision.get_by_role("button", name="Принять", exact=True)).to_have_count(0)
                decision.get_by_role("button", name="На доработку", exact=True).click()
                expect(task.get_by_role("button", name="Сдать с описанием", exact=True)).to_be_visible()
                returned = claim("T1")
                assert returned["status"] == "returned" and returned["result_id"] == accepted_result
                task.get_by_role("button", name="Сдать с описанием", exact=True).click()
                task.get_by_label("Описание ручной работы").fill("Reworked on owner's instruction")
                task.get_by_role("button", name="Сдать мой результат", exact=True).click()
                expect(decision.get_by_role("button", name="Принять", exact=True)).to_be_visible()
                assert claim("T1")["result_id"] != accepted_result
                assert claim("T1")["status"] == "awaiting_review"
                expect(task).to_contain_text("Попытка 2")
                decision.locator("textarea").fill("accepted new result")
                decision.get_by_role("checkbox").uncheck()
                decision.get_by_role("button", name="Принять", exact=True).click()
                expect(task).to_contain_text("Вы приняли")
                # The owner takes a task away from an agent: it is free at once, and what the agent hands in later is refused.
                late = work.take(companion, "alpha", "T3")
                taken = show_task("T3")
                expect(taken).to_contain_text("alpha")
                taken.get_by_role("button", name="Снять с агента", exact=True).click()
                expect(taken.get_by_role("button", name="Делаю сам", exact=True)).to_be_visible()
                assert claim("T3")["status"] == "free"
                try:
                    work.report(companion, "alpha", "T3", "late result", claim_id=late["id"])
                    raise AssertionError("a late result of the agent was taken in")
                except ValueError:
                    pass
                assert claim("T3")["status"] == "free"
                # Two agents took one task before claims existed: only the owner settles who goes on.
                for name in ("alpha", "beta"):
                    changes._record(companion, f"agent:{name}", "take", "T2", "legacy take")
                assert claim("T2")["status"] == "conflict"
                recovery = show_task("T2")
                expect(recovery).to_contain_text("взялись двое")
                expect(recovery.get_by_role("button", name="Делаю сам", exact=True)).to_have_count(0)
                recovery.get_by_role("button", name="Решить, кто делает", exact=True).click()
                recovery.get_by_label("Кто делает дальше: имя агента или «я». Пусто: никто, задача вернётся в список").fill("я")
                recovery.get_by_label("Почему так решили: это прочитают агенты").fill("old process inspected")
                recovery.get_by_label("Остальные остановлены").check()
                recovery.get_by_role("button", name="Записать решение", exact=True).click()
                expect(recovery).to_contain_text("делаете вы")
                r = claim("T2")
                assert r["holder"] == "owner" and r["checkpoint"] is None and r["recovery"]["checkpoint_unknown"]
                assert not external and not errors, {"external": external, "errors": errors}
                assert {p.name:p.read_bytes() for p in product.iterdir()} == before_files
                # A genuine queue rename must still display the stable claim in one task
                # card, with its current source text and note under the new raw hash.
                queue_file = product / "TASKS.md"
                old = next(row["id"] for row in changes.canonical_queue(companion)["items"] if "Old title" in row["title"])
                old_claim = work.take(companion, "alpha", old)
                renamed = queue_file.read_text(encoding="utf-8").replace("Old title.** Old detail.", "Renamed title.** Current detail.")
                queue_file.write_text(renamed, encoding="utf-8")
                new = next(row["id"] for row in changes.canonical_queue(companion)["items"] if "Renamed title" in row["title"])
                assert old != new
                changes.record_owner_event(companion, "note", new, "ALIAS NOTE: current requirement")
                page.reload()
                open_project(page, pid, "tasks")
                page.get_by_role("button", name=re.compile("Renamed title")).first.click()
                renamed_task = page.locator(f'.cx-task[data-task-id="{old}"]')
                expect(renamed_task).to_be_visible()
                expect(renamed_task).to_contain_text("Current detail")
                expect(renamed_task).to_contain_text("ALIAS NOTE: current requirement")
                expect(renamed_task.get_by_role("button", name="Делаю сам", exact=True)).to_have_count(0)
                assert claim(old)["claim_id"] == old_claim["id"]
                assert queue_file.read_text(encoding="utf-8") == renamed
                # Deliberately introduce a duplicate label; the UI must not offer
                # a take or placement control for the now disputed identity.
                ambiguous = renamed + "- [ ] **BB-AGENT-ENTRY-RESUME Duplicate title.**\n"
                queue_file.write_text(ambiguous, encoding="utf-8")
                page.reload()
                open_project(page, pid, "tasks")
                page.get_by_role("button", name=re.compile("Duplicate title")).first.click()
                disputed = page.locator('.cx-task').filter(has_text="Duplicate title")
                expect(disputed.locator('[data-identity-conflict="true"]')).to_be_visible()
                expect(disputed.get_by_role("button", name="Делаю сам", exact=True)).to_have_count(0)
                assert queue_file.read_text(encoding="utf-8") == ambiguous
                assert not external and not errors
                print(json.dumps({"handoff":True,"draft_survives_refresh":True,"draft_survives_same_project_reopen":True,"draft_survives_failed_reopen":True,"submit_with_new_claim":True,"owner_acceptance":True,"owner_recovery":True,
                                  "no_external_requests":True,"no_page_errors":True,"product_unchanged":True,
                                  "scope_owner_ui":True,"scope_draft_survives_refresh":True,"read_only_scope_allows_registers":True,"renamed_claim_and_note_in_one_card":True,"ambiguous_identity_blocks_take":True,"accepted_task_explicit_return":True,"new_result_requires_new_acceptance":True}))
                browser.close()
        finally:
            if server:
                server.should_exit = True
            if thread:
                thread.join(timeout=10)
            socket.socket.connect = real_connect


if __name__ == "__main__":
    main()
