"""A newer BuildBible: seen on its public home, brought here, checked and put in place of this one.

Only the program put by its Windows installer replaces itself. A copy of the sources says that a newer version is out and how to bring this
very copy to it. The question to the public home carries nothing about the person or this computer, not even the version; the program asks
once a day, however it was brought, until the owner turns that off. The first day it does not ask: it has just been brought, and there is time to turn the question off. The installer is taken only from the releases of the repository named in ``catalog/community.json`` and is
started only when its checksum is the one the release names.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .. import __version__
from .changes import _read_json, _write_json
from .reporting import community

FILE, FOLDER = "updates.json", "updates"
ASK_EVERY = 24 * 3600
FAILED_WAIT = 3600        # no network: the next page does not try again at once
SETUP = re.compile(r"BuildBible-Setup-[\w.+-]+\.exe")
SHA = re.compile(r"\b[0-9a-f]{64}\b")
MOST = 2 * 1024 ** 3
UNKNOWN = "Не получилось узнать о новой версии: нет ответа от GitHub. Проверьте интернет и попробуйте ещё раз."

_guard = threading.RLock()  # what is written down and what is going on change together: a page never sees one without the other
_work: Dict[str, Any] = {"step": ""}   # what this process does now: "", "download", "wait" or "install"
_asking = threading.Lock()


class Refused(ValueError):
    """The update does not start, and why, in the owner's words."""


def _saved(state: Path) -> Dict[str, Any]:
    return _read_json(Path(state) / FILE, {}) or {}


def _put(state: Path, **values: Any) -> Dict[str, Any]:
    """None takes a value away."""
    with _guard:
        now = {key: value for key, value in {**_saved(state), **values}.items() if value is not None}
        _write_json(Path(state) / FILE, now)
    return now


def number(version: str) -> tuple:
    """0.10.0 is after 0.9.2, and a version with letters (0.3.0-beta) is before the same one without them."""
    head, _, tail = version.strip().lstrip("vV").partition("-")
    parts = [int(part) for part in re.findall(r"\d+", head)]
    return (*(parts + [0, 0, 0, 0])[:4], not tail)


def installed() -> bool:
    from ..desktop import installed as home
    return os.name == "nt" and home() is not None


def sources() -> Optional[Path]:
    """The folder of the sources this program runs from; None for the installed program and for a package without its sources."""
    root = Path(__file__).resolve().parents[3]
    return root if not installed() and (root / "pyproject.toml").is_file() else None


def by_hand(version: str) -> Dict[str, Any]:
    """How a copy that does not replace itself comes to the new version: a clone by two commands, an unpacked archive by a new archive."""
    root, repository = sources(), community()["repository"]
    if root and (root / ".git").exists():
        call = "& " if os.name == "nt" else ""
        return {"way": "git", "commands": [f'git -C "{root}" pull', f'{call}"{sys.executable}" -m pip install -e "{root}[workbench]"']}
    return {"way": "archive", "archive": f"{repository}/archive/refs/tags/v{version}.zip"}


# ---- What is out there -------------------------------------------------------------------------------------

def _open(url: str, timeout: float = 15):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "BuildBible", "Accept": "application/vnd.github+json, */*"}), timeout=timeout)


def _files(repository: str) -> str:
    return f"{repository}/releases/download/"


def _news(body: str) -> str:
    """What changed. How to download and what Windows says about the file stands above the first heading: here it is of no use."""
    text = (body or "").replace("\r\n", "\n").strip()
    found = re.search(r"^#{2,4} ", text, re.M)
    return (text[found.start():] if found else text)[:20_000]


def _read_release(data: Dict[str, Any], repository: str) -> Dict[str, Any]:
    version = str(data.get("tag_name") or "").lstrip("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}(-[\w.]+)?", version):
        raise ValueError("the release has no version")
    files = {str(item.get("name")): item for item in data.get("assets") or [] if str(item.get("browser_download_url", "")).startswith(_files(repository))}
    setup = next((item for name, item in files.items() if SETUP.fullmatch(name)), None)
    found: Dict[str, Any] = {"version": version, "page": f"{repository}/releases/tag/v{version}", "news": _news(str(data.get("body") or "")),
                             "at": str(data.get("published_at") or "")}
    if setup:
        beside = files.get(f"{setup['name']}.sha256")
        found["setup"] = {"name": setup["name"], "url": setup["browser_download_url"], "size": int(setup.get("size") or 0),
                          "sha256": str(setup.get("digest") or "").removeprefix("sha256:"), "sums": beside["browser_download_url"] if beside else ""}
    return found


def ask(state: Path) -> Dict[str, Any]:
    """The latest release of the public home. No answer is remembered too, with its time."""
    repository = community()["repository"]
    with _asking:
        try:
            with _open(repository.replace("https://github.com/", "https://api.github.com/repos/", 1) + "/releases/latest") as answer:
                latest = _read_release(json.loads(answer.read(2_000_000).decode("utf-8")), repository)
        except (OSError, ValueError, KeyError, TypeError):
            return _put(state, tried_at=time.time(), silent=True)
        now = time.time()
        return _put(state, tried_at=now, asked_at=now, silent=None, latest=latest)


def _ask_if_time(state: Path, saved: Dict[str, Any]) -> None:
    if not saved.get("tried_at"):
        _put(state, tried_at=time.time())  # the first start: the day is counted from here
        return
    wait = FAILED_WAIT if saved.get("silent") else ASK_EVERY
    if 0 <= time.time() - float(saved["tried_at"]) < wait or _asking.locked():
        return
    threading.Thread(target=ask, args=(Path(state),), name="bb-updates", daemon=True).start()


# ---- What the page shows -----------------------------------------------------------------------------------

def _clear(state: Path) -> None:
    for old in (Path(state) / FOLDER).glob("BuildBible-Setup-*"):
        try:
            old.unlink()
        except OSError:
            pass  # the installer is still closing: the next look takes it


def _settle(state: Path, saved: Dict[str, Any]) -> Dict[str, Any]:
    """The Studio that opened after an installation says how it ended."""
    if _work["step"]:
        return saved
    if (saved.get("updated") or {}).get("to") == __version__:
        _clear(state)
    going = saved.get("installing")
    if not going:
        return saved
    if going["to"] == __version__:
        _clear(state)
        return _put(state, installing=None, failed=None, updated={"from": going["from"], "to": going["to"], "at": time.time()})
    return _put(state, installing=None, failed=f"Версия {going['to']} не поставилась, работает прежняя. Что случилось, записано в журнале: {going['log']}")


def overview(state: Path, *, look: bool = True) -> Dict[str, Any]:
    with _guard:
        saved, work = _settle(state, _saved(state)), dict(_work)
    itself = installed()
    auto = bool(saved.get("auto", True))
    if look and auto:
        _ask_if_time(state, saved)
    first = auto and not saved.get("asked_at") and not saved.get("silent")
    latest = saved.get("latest") or {}
    newer = bool(latest) and number(latest["version"]) > number(__version__)
    return {"version": __version__, "itself": itself, "auto": auto, "asked_at": saved.get("asked_at"),
            "first_at": float(saved.get("tried_at") or time.time()) + ASK_EVERY if first else None, "silent": UNKNOWN if saved.get("silent") else "",
            "newer": {key: latest.get(key) for key in ("version", "page", "news", "at")} | {"size": (latest.get("setup") or {}).get("size", 0)} if newer else None,
            "can": newer and itself and bool(latest.get("setup")), "by_hand": by_hand(latest["version"]) if newer and not itself else None, "failed": saved.get("failed", ""), "updated": saved.get("updated"), "work": work}


def set_auto(state: Path, on: bool) -> None:
    _put(state, auto=bool(on))


# ---- Bringing it here -------------------------------------------------------------------------------------

def _sum(path: Path) -> str:
    seen = hashlib.sha256()
    with open(path, "rb") as file:
        for piece in iter(lambda: file.read(1 << 20), b""):
            seen.update(piece)
    return seen.hexdigest()


def _promised(setup: Dict[str, Any]) -> str:
    """The checksum of the release: named by its list of files, by the file beside, or by both, and then the same."""
    named = {setup["sha256"]} if SHA.fullmatch(setup.get("sha256") or "") else set()
    if setup.get("sums"):
        with _open(setup["sums"]) as answer:
            named |= set(SHA.findall(answer.read(10_000).decode("utf-8", "replace").lower())[:1])
    if len(named) != 1:
        raise Refused("У этой версии нет верной контрольной суммы, поэтому ставить её нельзя. Напишите об этом: «Сообщить об ошибке BuildBible».")
    return named.pop()


def fetch(state: Path, setup: Dict[str, Any], stopped: Callable[[], bool] = lambda: False) -> Path:
    """The installer in the data folder, whole and with the promised checksum; a wrong one is not left there."""
    if not SETUP.fullmatch(setup["name"]) or not setup["url"].startswith(_files(community()["repository"])):
        raise Refused("Адрес установщика не похож на страницу выпусков BuildBible. Скачайте новую версию сами.")
    folder = Path(state) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    target, part = folder / setup["name"], folder / (setup["name"] + ".part")
    promised = _promised(setup)
    if target.is_file() and _sum(target) == promised:
        return target
    for old in folder.glob("BuildBible-Setup-*"):
        old.unlink(missing_ok=True)
    got = 0
    try:
        with _open(setup["url"], timeout=60) as answer, open(part, "wb") as out:
            for piece in iter(lambda: answer.read(1 << 18), b""):
                if stopped():
                    raise Refused("")
                got += len(piece)
                if got > MOST:
                    raise Refused("Файл больше, чем бывает установщик. Он не поставлен.")
                out.write(piece)
                _work["got"] = got
        if _sum(part) != promised:
            raise Refused("Скачанный файл не совпал с контрольной суммой, поэтому он удалён и не поставлен. Попробуйте ещё раз.")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


# ---- Putting it in place ----------------------------------------------------------------------------------

def _launch(setup: Path, port: int, log: Path) -> int:
    """The installer closes the Studio, replaces the program and opens the Studio on the same port (installer/BuildBible.iss, /OPEN)."""
    from ..desktop import environment
    log.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/OPEN={port}", f"/LOG={log}"], cwd=setup.parent, env=environment(),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)).wait()


def _carry_out(state: Path, latest: Dict[str, Any], port: int, busy: Callable[[], List[str]]) -> None:
    mine = _work
    stopped = lambda: bool(mine.get("stop"))
    try:
        setup = fetch(state, latest["setup"], stopped)
        while not stopped():
            left = busy()
            if not left:
                break
            mine.update(step="wait", waits=left[:4])
            time.sleep(3)
        if stopped():
            raise Refused("")
        log = Path(state) / "logs" / "update.log"
        mine.update(step="install", waits=[])
        _put(state, failed=None, updated=None, installing={"from": __version__, "to": latest["version"], "log": str(log)})
        _launch(setup, port, log)  # a good installer closes this Studio, so nothing below happens
        said = f"Установщик закрылся и ничего не поставил, работает прежняя версия. Что случилось, записано в журнале: {log}"
    except Refused as why:
        said = str(why)
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
        said = "Скачать новую версию не получилось: связь с GitHub оборвалась. Проверьте интернет и попробуйте ещё раз."
    except OSError as why:
        said = f"Обновить не получилось: {why.strerror or why}. Проверьте, есть ли место на диске, где лежат данные BuildBible."
    with _guard:
        _put(state, failed=said or None, installing=None)
        mine.clear()
        mine["step"] = ""


def begin(state: Path, port: int, busy: Callable[[], List[str]]) -> Dict[str, Any]:
    now = overview(state, look=False)
    if not now["can"]:
        raise Refused("Обновлять нечего: стоит последняя версия." if now["itself"] and not now["newer"] else "Эта копия BuildBible себя не обновляет.")
    with _guard:
        if _work["step"]:
            return dict(_work)
        _work.clear()
        _work.update(step="download", got=0, size=now["newer"]["size"], version=now["newer"]["version"])
    _put(state, failed=None)
    threading.Thread(target=_carry_out, args=(Path(state), _saved(state)["latest"], port, busy), name="bb-update", daemon=True).start()
    return dict(_work)


def stop() -> None:
    """Until the installer has started, the owner may change his mind."""
    if _work["step"] in ("download", "wait"):
        _work["stop"] = True
