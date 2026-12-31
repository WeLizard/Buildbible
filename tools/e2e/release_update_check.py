"""The way of an owner from the previous release to the newest one: the released installer, the button in the Studio, the new program in its place.

    python tools/e2e/release_update_check.py --dir D:\\check --out artifacts/release-update [--start 0.2.2]

``setup_check.py`` proves a built installer without a release and without the network. Here everything is real: the previous version is taken from
the releases on GitHub and installed, a project is made in it, and a browser presses what the owner presses. It needs the network and a Windows
without BuildBible; ``release-update.yml`` runs it on GitHub each time a release is opened.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

from buildbible.onboarding.reporting import community
from buildbible.onboarding.updates import SETUP, number
from buildbible.server.reach import login_url_from_running_studio
from installed_check import request, write
from setup_check import free_port, registered, wait_for

TASK = "Проект, который был до обновления"


def fetch(url: str) -> bytes:
    headers = {"User-Agent": "BuildBible", "Accept": "application/vnd.github+json, */*"}
    if os.environ.get("GH_TOKEN") and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as answer:
        return answer.read()


def way(releases: list, start: str = "") -> tuple:
    """From which release to which: the newest open one, and before it the one named or the nearest that has an installer."""
    whole = [r for r in releases if not r["draft"] and not r["prerelease"] and any(SETUP.fullmatch(a["name"]) for a in r["assets"])]
    whole.sort(key=lambda r: number(r["tag_name"]), reverse=True)
    before = [r for r in whole[1:] if not start or number(r["tag_name"]) == number(start)]
    if not before:
        raise SystemExit(f"There is no earlier release with an installer{f' {start}' if start else ''}: nothing to update from.")
    return before[0], whole[0]


def main() -> int:
    from playwright.sync_api import expect, sync_playwright
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="an empty or missing folder for the check")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", default="", help="the version to update from; without it the one before the newest")
    args = parser.parse_args()
    root, out = args.dir.resolve(), args.out.resolve()
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"The folder is not empty: {root}")
    if registered():
        raise SystemExit(f"BuildBible is already installed here: {registered()['InstallLocation']}. The check would replace it.")
    out.mkdir(parents=True, exist_ok=True)
    home = community()["repository"].replace("https://github.com/", "https://api.github.com/repos/", 1)
    before, after = way(json.loads(fetch(home + "/releases?per_page=30")), args.start)
    old, new = before["tag_name"].lstrip("v"), after["tag_name"].lstrip("v")
    program, data, product, port = root / "program", root / "data", root / "product", free_port()
    write(product, "TASKS.md", "- [ ] **T1 Проверить обновление.**\n")
    env = {**os.environ, "BUILDBIBLE_STATE_DIR": str(data), "BUILDBIBLE_AGENT_HOME": str(root / "home"), "BUILDBIBLE_CLIENT_BIN_DIR": str(root / "home")}
    (root / "home").mkdir()
    pythonw, base = program / "python/pythonw.exe", f"http://127.0.0.1:{port}"
    checks, times, errors = {}, {}, []

    def desktop(*words: str) -> int:
        return subprocess.run([str(pythonw), "-I", "-m", "buildbible.desktop", "--port", str(port), *words], env=env, timeout=200).returncode

    try:
        file = next(a for a in before["assets"] if SETUP.fullmatch(a["name"]))
        setup = root / file["name"]
        setup.write_bytes(fetch(file["browser_download_url"]))
        checks["the_released_file_is_whole"] = file["digest"] == "sha256:" + hashlib.sha256(setup.read_bytes()).hexdigest()
        checks["the_previous_version_is_installed"] = subprocess.run(
            [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/LANG=ru", "/TASKS=", f"/DIR={program}", f"/LOG={out / 'install.log'}"],
            env=env).returncode == 0 and registered().get("DisplayVersion") == old
        checks["it_starts"] = desktop("--no-browser") == 0
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU")
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(login_url_from_running_studio(base, data))
            project = request(context, base, "/api/connected", {"product": str(product), "companion": str(root / "companion"), "private": []})["project_id"]
            request(context, base, f"/api/connected/{project}/events", {"kind": "create", "text": TASK})
            # what the owner does
            line, window = page.locator("#nav-update"), page.locator("dialog.tp-update")
            expect(line).to_have_text(f"BuildBible {old}", timeout=20000)
            line.click()
            for _ in range(6):  # GitHub answers a limited number of questions an hour from one address, and the machines there share theirs
                window.get_by_role("button", name="Проверить сейчас").click()
                expect(window.get_by_role("button", name="Проверить сейчас")).to_be_enabled(timeout=30000)
                if window.get_by_text(f"Вышла версия {new}. У вас {old}.").count():
                    break
                page.wait_for_timeout(20000)
            expect(window).to_contain_text(f"Вышла версия {new}. У вас {old}.")
            checks["the_window_names_the_new_version"] = True
            page.screenshot(path=str(out / "1-new-version.png"))
            started = time.monotonic()
            window.get_by_role("button", name=f"Обновить до {new}").click()
            expect(window.get_by_role("status")).to_contain_text(re.compile("Скачиваю|Ставлю"), timeout=20000)
            page.screenshot(path=str(out / "2-downloading.png"))
            expect(line).to_have_text(f"BuildBible {new}", timeout=420000)  # nobody touches the page: it waits for the new Studio itself
            times["from the button to the new version"] = round(time.monotonic() - started, 1)
            checks["the_page_comes_back_by_itself"] = True
            line.click()
            expect(window).to_contain_text(f"Обновлена с {old}")
            page.screenshot(path=str(out / "3-updated.png"))
            checks["the_window_says_what_it_was"] = True
            window.get_by_role("button", name="Закрыть").click()
            events = json.dumps(request(context, base, f"/api/connected/{project}"), ensure_ascii=False)
            checks["the_project_is_in_its_place"] = TASK in events and [p["id"] for p in request(context, base, "/api/connected")] == [project]
            now = request(context, base, "/api/updates")
            checks["nothing_more_to_update"] = now["version"] == new and not now["newer"] and not now["failed"]
            checks["no_errors_on_the_page"] = not errors
            browser.close()
        checks["windows_lists_the_new_version"] = wait_for(lambda: registered().get("DisplayVersion") == new, 20)
        checks["the_installer_is_cleared_away"] = wait_for(lambda: not list((data / "updates").glob("*")), 30)
    except Exception as exc:  # what is not true yet stays named in the report
        checks["ended_without_an_error"] = False
        errors.append(f"{type(exc).__name__}: {exc}"[:3000])
    finally:
        if (data / "logs/update.log").is_file():
            shutil.copy2(data / "logs/update.log", out / "update.log")
        if pythonw.is_file():
            desktop("--stop", "--all")
        if (program / "unins000.exe").is_file():
            subprocess.run([str(program / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/REMOVEDATA=yes"], env=env)
            checks["removed_completely"] = wait_for(lambda: not program.exists() and not data.exists()) and not registered()
        report = {"from": old, "to": new, "checks": checks, "seconds": times, "errors": errors}
        (out / "release_update.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = bool(checks) and all(checks.values())
    if ok:
        shutil.rmtree(root, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
