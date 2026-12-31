"""Exercise pairing through a real HTTPS proxy with a throwaway Studio."""
from contextlib import ExitStack
import os
from pathlib import Path
import re
import socket
import tempfile
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

from buildbible.server.app import create_app
from https_relay import https_proxy


def listener(stack, app):
    sock = stack.enter_context(socket.socket())
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, lifespan="off",
                                          access_log=False, log_level="error"))
    worker = Thread(target=server.run, kwargs={"sockets": [sock]})
    worker.start()

    def stop():
        server.should_exit = True
        worker.join(10)

    stack.callback(stop)
    deadline = monotonic() + 10
    while not server.started:
        if monotonic() >= deadline:
            raise RuntimeError("Studio listener did not start")
        sleep(.02)
    return port


def main():
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="bb-mobile-gateway-")))
        proxy = https_proxy(stack, folder)
        origin = f"https://localhost:{proxy.server_port}"
        path = folder / "bb.db"
        local = create_app(path, mobile_origin=origin)
        proxy.upstream = listener(stack, create_app(path, mobile_origin=origin, mobile_only=True))
        desktop = f"http://127.0.0.1:{listener(stack, local)}"
        worker = Thread(target=proxy.serve_forever)
        worker.start()
        stack.callback(worker.join, 10)
        stack.callback(proxy.shutdown)
        product = folder / "product"
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 Проверить документ.**\n", encoding="utf-8")
        (product / "README.md").write_text("# Мобильная проверка\n", encoding="utf-8")
        (product / ".env").write_text("PRIVATE_EXAMPLE=fixture\n", encoding="utf-8")
        code = local.state.session_mgr.issue_bootstrap_code()
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(executable_path=os.environ.get("BUILDBIBLE_CHROMIUM") or None)
        stack.callback(browser.close)
        owner = browser.new_page()
        owner.set_default_timeout(8000)
        owner.goto(f"{desktop}/auth/bootstrap?code={code}")
        response = owner.request.post(desktop + "/api/connected", headers={"Origin": desktop},
                                      data={"product": str(product), "companion": str(folder / "companion"), "private": []})
        assert response.ok, response.text()
        owner.locator("#mobile-device-open").click()
        owner.get_by_label("Название телефона").fill("Chromium")
        with owner.expect_response(lambda r: urlsplit(r.url).path == "/api/mobile-device/pairings", timeout=8000) as pending:
            owner.get_by_role("button", name="Показать QR-код").click()
        pairing = pending.value.json()
        assert pairing["qr"].startswith("data:image/png;base64,")
        expect(owner.get_by_role("img", name="QR-код для привязки телефона")).to_be_visible()
        phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                                 has_touch=True, ignore_https_errors=True)
        phone.set_default_timeout(8000)
        assert phone.request.get(origin + "/api/connected").status == 401
        phone.goto(pairing["url"])
        assert not urlsplit(phone.url).fragment
        phone.get_by_role("button", name="Привязать телефон").tap()
        verification = phone.locator("#pair-verify")
        expect(verification).to_have_text(re.compile(r"^\d{6}$"))
        assert phone.request.get(origin + "/api/connected").status == 401
        owner.get_by_role("button", name="Обновить список").click()
        expect(owner.get_by_text("· код " + verification.inner_text(), exact=False)).to_be_visible()
        owner.get_by_role("button", name="Подтвердить доступ").click()
        projects = phone.get_by_role("region", name="Проекты")  # a linked phone opens on the Studio's main page
        projects.get_by_role("button", name="product", exact=True).tap()
        select = phone.get_by_role("combobox", name="Раздел проекта")
        expect(select).to_be_visible()
        for section in ("tasks", "docs", "timeline", "agents", "tools"):
            select.select_option(section)
            expect(phone.locator(f"#pj-panel-{section}")).to_be_visible()
        project_file = origin + "/api/connected/product/file"
        assert phone.request.get(project_file, params={"path": "README.md"}).ok
        assert phone.request.get(project_file, params={"path": ".env"}).status == 404
        assert phone.request.get(origin + "/api/fs/browse").status == 403
        session = phone.request.get(origin + "/api/session").json()
        assert session["mobile"] and not session["is_owner"]
        revoked = owner.request.delete(desktop + f"/api/mobile-device/{session['actor_id']}",
                                       headers={"Origin": desktop})
        assert revoked.status == 204
        assert phone.request.get(origin + "/api/connected").status == 401
        print("HTTPS gateway, QR pairing, five Studio sections, private file guard and revocation: PASS")


if __name__ == "__main__":
    main()
