"""V-111 part 1: browser notifications end to end, in real Firefox and through a real push service.

Needs the internet: Firefox subscribes at its own push service, the Studio sends there, the service delivers to the
browser. A throwaway Studio and project only (temp folder, removed at the end); no owner data, keys or settings.
Not part of the test suite because of the network; run by hand after changing push.py, sw.js or the panel:

    python tools/e2e/push_check.py [--shot panel.png]

Prints a JSON report; exits 1 if a step failed. ``--shot`` saves the panel turned on, at a phone's width.

By hand: it needs the internet and the push service of Firefox; a failure of theirs would be a failure of ours.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from buildbible.onboarding import push  # noqa: E402
from buildbible.server.app import create_app  # noqa: E402

NOTIFICATIONS = "navigator.serviceWorker.getRegistration('/static/').then(r => r ? r.getNotifications() : [])" \
                ".then(list => list.map(n => ({title: n.title, body: n.body, url: n.data && n.data.url})))"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(page, title: str, timeout: float = 45.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = [n for n in page.evaluate(NOTIFICATIONS) if n["title"] == title]
        if found:
            return found[0]
        time.sleep(0.5)
    raise AssertionError(f"no notification «{title}» within {timeout:.0f} s: {page.evaluate(NOTIFICATIONS)}")


def main(shot: str = "") -> int:
    report: dict = {"steps": []}
    with tempfile.TemporaryDirectory(prefix="bb-push-e2e-") as temp:
        temp = Path(temp)
        # Agent client settings and programs: empty places, not the real ones.
        os.environ["BUILDBIBLE_AGENT_HOME"] = str(temp / "agent-home")
        (temp / "no-clients").mkdir()
        os.environ["BUILDBIBLE_CLIENT_BIN_DIR"] = str(temp / "no-clients")
        os.environ["CODEX_HOME"] = str(temp / "agent-home" / ".codex")
        product = temp / "product"
        product.mkdir()
        (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
        (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
        app = create_app(temp / "state" / "bb.db")
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)
        app.state.push_notifier.stop()  # this check drives the rounds itself
        notifier = app.state.push_notifier
        base = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as playwright:
                browser = playwright.firefox.launch(firefox_user_prefs={
                    # the browser build for tests switches its push service off; the real one is used here
                    "dom.push.enabled": True, "dom.push.connection.enabled": True,
                    "dom.push.serverURL": "wss://push.services.mozilla.com/",
                    "permissions.default.desktop-notification": 1})
                context = browser.new_context(locale="ru-RU")
                page = context.new_page()
                page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
                page.goto(base + "/?view=attention")
                panel = page.locator("#push-panel")
                panel.get_by_role("button", name="Включить").click()
                expect(panel).to_contain_text("Уведомления на этом устройстве включены", timeout=30000)
                expect(panel).not_to_contain_text("null")
                device = push.devices(notifier.state_dir)
                report["steps"].append({"subscribed": device[0]["label"]})

                panel.get_by_role("button", name="Проверить").click()
                expect(panel).to_contain_text("Отправлено", timeout=30000)
                shown = wait_for(page, "BuildBible: уведомления работают")
                if shot:
                    page.set_viewport_size({"width": 400, "height": 800})
                    panel.screenshot(path=shot)
                    page.set_viewport_size({"width": 1280, "height": 800})
                report["steps"].append({"test_notification": shown})

                pid = page.evaluate("""p => fetch('/api/connected', {method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({product: p})}).then(r => r.json()).then(d => d.project_id)""", str(product))
                push.tick(notifier.state_dir, notifier.waiting)  # what waits already is not news
                page.evaluate("""pid => fetch(`/api/connected/${pid}/manual-work`, {method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({action: 'result', task: 'T1', text: 'Сделал руками'})})""", pid)
                sent = push.tick(notifier.state_dir, notifier.waiting)
                assert sent and all(r["ok"] for r in sent), sent
                name = next(r["name"] for r in notifier.waiting() if r["id"] == pid)
                news = wait_for(page, f"{name}: сделано, примите или верните")
                report["steps"].append({"attention_notification": news})

                page.goto(base + news["url"])  # what a click opens in a new window
                picked = page.locator("button.at-q.is-on")
                expect(picked).to_contain_text("Сделал руками", timeout=15000)
                assert "wait=" not in page.url, page.url
                report["steps"].append({"opened": picked.inner_text()[:120]})

                panel = page.locator("#push-panel")
                panel.get_by_role("button", name="Выключить").click()
                expect(panel.get_by_role("button", name="Включить")).to_be_enabled(timeout=15000)
                expect(panel).not_to_contain_text("Ещё включены")
                assert push.devices(notifier.state_dir) == [], panel.inner_text()
                report["steps"].append({"turned_off": True})
                browser.close()
            report["ok"] = True
        except Exception as exc:  # noqa: BLE001 - the report says which step failed
            report["ok"], report["error"] = False, f"{type(exc).__name__}: {exc}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--shot", default="", help="save the panel turned on, 400 px wide, to this PNG")
    raise SystemExit(main(parser.parse_args().shot))
