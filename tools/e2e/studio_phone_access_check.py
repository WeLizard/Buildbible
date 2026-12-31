"""«Доступ с телефона» from a clean Studio, the way a person does it (owner's request 31.12.2026).

A throwaway Studio with its own state folder; the tunnel is played by https_relay.py, found on PATH like a real
tunnel program, so nothing is installed and nothing faces the internet. In the window: choose the way, switch it
on, show the QR. An Android-like phone links by the QR, an iPhone-like app by the short code; the owner confirms
both; strangers and the owner's key are refused at the entrance; switching off closes it.

    python tools/e2e/studio_phone_access_check.py [folder for pictures]

With a folder, the window is photographed at the widths the Studio is checked at, and the phone pages at 390x844."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

from buildbible.onboarding import remote_access
from studio_stand import owner_page, running

HERE = Path(__file__).resolve().parent
WIDTHS = [(1600, 950), (1000, 850), (820, 900), (600, 900), (400, 850), (390, 844)]
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/18.2 Mobile/15E148 Safari/604.1")


def tunnel_on_path(folder: Path) -> dict:
    """``relaytunnel`` on PATH starts the relay, as a tunnel program would be found."""
    folder.mkdir(parents=True, exist_ok=True)
    relay = HERE / "https_relay.py"
    if os.name == "nt":
        (folder / "relaytunnel.cmd").write_text(f'@"{sys.executable}" "{relay}" %*\r\n', encoding="ascii")
    else:
        script = folder / "relaytunnel"
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{relay}" "$@"\n', encoding="ascii")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ)
    env["PATH"] = str(folder) + os.pathsep + env.get("PATH", "")
    return env


def catalog_with_relay(path: Path) -> Path:
    data = remote_access.load()
    way: dict = {key: "—" for key in remote_access._TEXT}
    way.update({"id": "relay-check", "title": "Проверочный туннель", "steady": False, "limits": [],
                "about": "Туннель для этой проверки: работает только на этом компьютере.",
                "who_sees": "Никто, кроме этого компьютера.", "price": "Бесплатно.",
                "find": {"commands": ["relaytunnel"]}, "run": ["{port}"],
                "address_from": {"output": r"https://localhost:[0-9]+"}})
    data["ways"].append(way)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def photograph(page, shots: Path | None, name: str) -> None:
    """The open window at every width: its top and, scrolled, its bottom."""
    if shots is None:
        return
    body = page.locator(".pa-body")
    for width, height in WIDTHS:
        page.set_viewport_size({"width": width, "height": height})
        body.evaluate("node => { node.scrollTop = 0; }")
        page.screenshot(path=str(shots / f"{name}-{width}-top.png"))
        detail = page.locator(".pa-detail")
        if detail.is_visible():  # what the chosen way needs, from its first line
            detail.evaluate("node => node.scrollIntoView({block: 'start'})")
            page.screenshot(path=str(shots / f"{name}-{width}-way.png"))
        body.evaluate("node => { node.scrollTop = node.scrollHeight; }")
        page.screenshot(path=str(shots / f"{name}-{width}-bottom.png"))
    page.set_viewport_size({"width": 1440, "height": 900})
    body.evaluate("node => { node.scrollTop = 0; }")


def phone(browser, errors: list, **options):
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                  ignore_https_errors=True, **options)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.on("pageerror", lambda e: errors.append(f"phone: {e}"))
    return context, page


def approve(owner, verification: str) -> None:
    row = owner.locator(".pa-devices li", has_text=f"код {verification}")
    expect(row).to_be_visible(timeout=15000)  # the window asks for the list every few seconds while a QR is shown
    row.get_by_role("button", name="Подтвердить доступ").click()
    expect(owner.locator(".pa-devices li", has_text=f"код {verification}")).to_have_count(0)


def main() -> None:
    expect.set_options(timeout=20000)  # the phone page loads the whole Studio; a busy machine needs more than 5 s
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="bb-phone-access-")))
        (folder / "state").mkdir()
        studio = stack.enter_context(running(folder / "state"))
        app, base = studio
        access = app.state.remote_access
        access.catalog_path = catalog_with_relay(folder / "ways.json")
        access.env = tunnel_on_path(folder / "bin")
        stack.callback(access.shutdown)  # the tunnel and the entrance work in the state folder: stop them before it goes
        product = folder / "product"
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(executable_path=os.environ.get("BUILDBIBLE_CHROMIUM") or None)
        stack.callback(browser.close)
        owner, _ = stack.enter_context(owner_page(browser, studio, product, folder / "companion",
                                                  {"TASKS.md": "- [ ] **T1 Проверить телефон.**\n".encode(),
                                                   "README.md": "# Проверка телефона\n".encode()}))
        owner.set_default_timeout(15000)
        errors: list = []

        # The tray icon and the installer open the window by the address «#phone».
        owner.goto(base + "/#phone")
        dialog = owner.get_by_role("dialog", name="Доступ с телефона")
        expect(dialog).to_be_visible()
        assert not urlsplit(owner.url).fragment
        expect(dialog.get_by_text("Доступ с телефона выключен.")).to_be_visible()
        expect(dialog.get_by_role("radio")).to_have_count(len(access.ways()))
        photograph(owner, shots, "window-off")
        dialog.get_by_role("radio", name=re.compile("Свой сервер по SSH")).click()
        dialog.get_by_label("Сервер для SSH").fill("bb@relay.example.net")
        dialog.get_by_label("Порт туннеля на сервере").fill("18791")
        dialog.get_by_label("Адрес сервера для телефона").fill("studio.example.net")
        expect(dialog.locator(".pa-setup pre")).to_contain_text("reverse_proxy 127.0.0.1:18791")
        photograph(owner, shots, "window-ssh")

        dialog.get_by_role("radio", name=re.compile("Проверочный туннель")).click()
        expect(dialog.get_by_text("Никто, кроме этого компьютера.")).to_be_visible()
        dialog.get_by_role("button", name="Включить", exact=True).click()
        expect(dialog.locator(".pa-statebox.is-on")).to_be_visible(timeout=120000)
        origin = dialog.locator(".pa-state a").get_attribute("href")
        assert origin and re.fullmatch(r"https://localhost:\d+", origin), origin
        assert app.state.mobile_devices.origin == origin
        photograph(owner, shots, "window-on")

        # A phone with Android: the QR leads to the page that links it.
        dialog.get_by_label("Название телефона").fill("Android")
        with owner.expect_response(lambda r: urlsplit(r.url).path == "/api/mobile-device/pairings") as pending:
            dialog.get_by_role("button", name="Показать QR-код").click()
        pairing = pending.value.json()
        expect(dialog.get_by_role("img", name="QR-код для привязки телефона")).to_be_visible()
        expect(dialog.locator(".pa-short")).to_have_text(pairing["short"])
        photograph(owner, shots, "window-qr")
        android_context, android = phone(browser, errors)
        assert android.request.get(origin + "/api/connected").status == 401  # a stranger
        assert android.request.get(origin + "/api/connected", headers={
            "X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}).status == 401  # the owner's key
        android.goto(pairing["url"])
        android.get_by_role("button", name="Привязать телефон").tap()
        verify = android.locator("#pair-verify")
        expect(verify).to_have_text(re.compile(r"^\d{6}$"))
        if shots:
            android.screenshot(path=str(shots / "phone-android-confirm.png"))
        assert android.request.get(origin + "/api/connected").status == 401  # not confirmed yet
        approve(owner, verify.inner_text())
        started = time.monotonic()
        expect(android.get_by_role("region", name="Проекты")).to_contain_text("product", timeout=120000)  # main page
        print(f"the phone opened the Studio in {time.monotonic() - started:.1f} s", flush=True)
        install = android.get_by_role("region", name="Студия на экране телефона")
        expect(install).to_be_visible()
        if shots:
            android.screenshot(path=str(shots / "phone-android-app.png"))
        assert android.request.get(origin + "/api/fs/browse").status == 403
        install.get_by_role("button", name="Скрыть").tap()
        expect(install).to_have_count(0)

        # An iPhone app on the home screen keeps no Safari sign-in: it is linked by the short code.
        iphone_context, iphone = phone(browser, errors, user_agent=IPHONE)
        iphone.goto(origin + "/")
        assert urlsplit(iphone.url).path == "/pair"
        expect(iphone.get_by_label("Код с ПК")).to_be_visible()
        expect(iphone.get_by_text("Сначала поставьте Студию на экран „Домой“")).to_be_visible()
        if shots:
            iphone.screenshot(path=str(shots / "phone-iphone-code.png"))
        dialog.get_by_label("Название телефона").fill("iPhone")
        with owner.expect_response(lambda r: urlsplit(r.url).path == "/api/mobile-device/pairings") as pending:
            dialog.get_by_role("button", name="Показать QR-код").click()
        short = pending.value.json()["short"]
        sent = []
        iphone.on("request", lambda r: sent.append(r) if urlsplit(r.url).path == "/pair" and r.method == "POST" else None)
        iphone.get_by_label("Код с ПК").fill("ABCD-EFG0")  # a slip of the finger is caught on the phone
        iphone.get_by_role("button", name="Привязать по коду").tap()
        expect(iphone.get_by_role("status")).to_contain_text("Букв I и O и цифр 0 и 1")
        assert not sent, "a code with 0 was sent to the Studio and counted as a wrong try"
        iphone.get_by_label("Код с ПК").fill(short.lower())
        iphone.get_by_role("button", name="Привязать по коду").tap()
        verify = iphone.locator("#pair-verify")
        expect(verify).to_have_text(re.compile(r"^\d{6}$"))
        approve(owner, verify.inner_text())
        expect(iphone.get_by_role("region", name="Проекты")).to_contain_text("product")
        if shots:
            iphone.screenshot(path=str(shots / "phone-iphone-app.png"))
        expect(dialog.locator(".pa-devices li")).to_have_count(2)

        # Switched off: the entrance is closed, the list of phones stays.
        dialog.get_by_role("button", name="Выключить").click()
        expect(dialog.get_by_text("Доступ с телефона выключен.")).to_be_visible()
        try:
            refused = android.request.get(origin + "/api/session", timeout=5000).status
        except PlaywrightError:
            refused = None
        assert refused is None, f"the entrance still answers: {refused}"
        assert app.state.mobile_devices is None
        expect(dialog.locator(".pa-devices li")).to_have_count(2)
        android_context.close()
        iphone_context.close()
        assert not errors, "\n".join(errors)
        print("Phone access from a clean Studio: way chosen and switched on, QR and short code linking, "
              "strangers and the owner's key refused, install hint, switching off: PASS")


if __name__ == "__main__":
    main()
