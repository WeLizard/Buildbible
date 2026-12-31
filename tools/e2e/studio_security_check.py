"""Browser check of the Studio security gate (package 0B, WeLizard/BuildBible#2).

Starts a throwaway server, drives real Chromium through the anonymous and the
signed-in Studio, and fuzzes the Markdown sanitizer. Exit code 0 only if every
check holds. Requires: ``pip install playwright`` and a Chromium build
(``python -m playwright install chromium`` or ``BUILDBIBLE_CHROMIUM=<path>``).

    python tools/e2e/studio_security_check.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from buildbible.server.app import create_app  # noqa: E402

XSS_PAYLOADS = {
    "script": "<script>window.__pwned=1</script>ok",
    "img_onerror": '<img src=x onerror="window.__pwned=1">',
    "js_href": '<a href="javascript:window.__pwned=1">x</a>',
    "js_href_tab": '<a href="java\tscript:window.__pwned=1">x</a>',
    "js_href_entity": '<a href="&#106;avascript:window.__pwned=1">x</a>',
    "svg_onload": '<svg onload="window.__pwned=1"><circle/></svg>',
    "iframe_srcdoc": '<iframe srcdoc="<script>parent.__pwned=1</script>"></iframe>',
    "data_html_link": '<a href="data:text/html,<script>alert(1)</script>">x</a>',
    "meta_refresh": '<meta http-equiv=refresh content="0;url=javascript:alert(1)">',
    "unknown_wrapper_handler": '<details open ontoggle="window.__pwned=1"><summary>s</summary></details>',
    "nested_unknown": '<foo><img src=x onerror="window.__pwned=1"></foo>',
}
SAFE_MARKDOWN = '<h2 id="a">T</h2><p><a href="https://example.com">link</a> <input type="checkbox" checked></p>'


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _sanitizer_source() -> str:
    js = (ROOT / "src/buildbible/web/studio.js").read_text(encoding="utf-8")
    start = js.index("  const SANITIZE_ALLOWED_TAGS")
    end = js.index("  async function api(path")
    return js[start:end] + "\nwindow.__sanitize = sanitizeHtml;\n"


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="bb-e2e-"))
    (tmp / "no-clients").mkdir()  # never the real agent home or clients
    os.environ.update(BUILDBIBLE_AGENT_HOME=str(tmp / "agent-home"), CODEX_HOME=str(tmp / "agent-home" / ".codex"),
                      BUILDBIBLE_CLIENT_BIN_DIR=str(tmp / "no-clients"))
    app = create_app(tmp / "e2e.db")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    login = f"{base}/auth/bootstrap?code={app.state.session_mgr.issue_bootstrap_code()}"

    checks: dict[str, bool] = {}
    details: dict[str, object] = {}
    launch = {"executable_path": os.environ["BUILDBIBLE_CHROMIUM"]} if os.environ.get("BUILDBIBLE_CHROMIUM") else {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch)

            anon = browser.new_context().new_page()
            anon.goto(base + "/")
            anon.wait_for_timeout(1500)
            checks["anonymous sees sign-in banner"] = anon.locator("#signin-required-banner").count() == 1
            checks["anonymous API is 401"] = anon.evaluate("fetch('/api/projects').then(r => r.status)") == 401

            page = browser.new_context().new_page()
            errors: list[str] = []
            violations: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: violations.append(m.text)
                    if "Content Security Policy" in m.text or "Refused" in m.text else None)
            page.goto(login)
            page.wait_for_timeout(2500)
            checks["login redirects to Studio"] = page.url == base + "/"
            checks["owner session active"] = page.evaluate("fetch('/api/session').then(r => r.json())")["is_owner"]
            checks["owner cookie hidden from JS"] = not page.evaluate("document.cookie.includes('buildbible_owner_token')")
            checks["owner can create project"] = page.evaluate(
                "p => fetch('/api/projects', {method: 'POST', headers: {'Content-Type': 'application/json'},"
                " body: JSON.stringify({id: 'e2e', name: 'E2E', root_path: p})}).then(r => r.status)",
                str(tmp / "proj")) == 201
            checks["demo product sections hidden in bare core"] = page.evaluate(
                "[...document.querySelectorAll('[data-extension]')].every(el => el.hidden)")
            checks["no external iframe loaded in bare core"] = page.evaluate(
                "[...document.querySelectorAll('iframe')].every(f => !f.getAttribute('src'))")
            checks["node graph module loaded under CSP"] = page.evaluate("typeof window.NodeGraphEngine") == "function"
            checks["no page errors"] = not errors
            checks["no CSP violations"] = not violations
            details["page_errors"], details["csp_violations"] = errors, violations

            replay = browser.new_context().new_page().goto(login)
            checks["login link is single use"] = replay.status == 403

            lab = browser.new_page()
            lab.set_content("<div id=out></div>")
            lab.add_script_tag(content=_sanitizer_source())
            rendered = {k: lab.evaluate(
                "h => { const r = window.__sanitize(h); document.getElementById('out').innerHTML = r; return r; }", v)
                for k, v in XSS_PAYLOADS.items()}
            lab.wait_for_timeout(800)
            checks["no XSS payload executed"] = lab.evaluate("window.__pwned || 0") == 0
            checks["no script/handler/javascript: survives"] = not any(
                bad in html.lower() for html in rendered.values()
                for bad in ("<script", "onerror", "onload", "ontoggle", "javascript:", "<iframe", "<svg", "<meta"))
            safe = lab.evaluate("h => window.__sanitize(h)", SAFE_MARKDOWN)
            checks["ordinary markdown preserved"] = 'href="https://example.com"' in safe and "<h2" in safe
            details["sanitized"] = rendered
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)  # the throwaway database and tokens are not left in TEMP

    print(json.dumps({"checks": checks, "details": details}, ensure_ascii=False, indent=1))
    failed = [name for name, ok in checks.items() if not ok]
    print("FAILED: " + ", ".join(failed) if failed else f"OK: {len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
