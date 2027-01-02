"""A report about BuildBible itself: a draft for its public home, without anything personal. Nothing is sent from here.

A person (the Studio's window) or an agent (``buildbible issue-draft``) says what happened. The draft gets the version and
the system, loses what this computer knows to be private, and comes back whole, to be read before it goes anywhere. The
address, the kinds of reports and their questions are data: ``catalog/community.json``.
"""
from __future__ import annotations

import functools
import json
import platform
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import urlencode

from .. import __version__
from ..storage.db import get_default_db_path
from .changes import _read_json, _write_json
from .observe import _git

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "catalog" / "community.json"
FACTS = "system"  # the field of every form that gets the version and the system
MOST = 20_000
URL_LIMIT = 7000  # a longer address is refused on the other side: then the text goes through the clipboard
KEY = "ключ или пароль"
KEY_SEEN = "В тексте был ключ или пароль. Здесь он убран, но если его видел кто-то ещё, замените его там, где он выдан."
CHECK_YOURSELF = "Имена людей, персонажей и файлов BuildBible не узнаёт: прочитайте текст и уберите их сами."


@functools.lru_cache(maxsize=1)
def community() -> Dict[str, Any]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    if data.get("schema") != "bb.community/1" or not re.fullmatch(r"https://[\w.-]+/[\w.-]+/[\w.-]+", data.get("repository", "")):
        raise ValueError(f"{DATA.name}: нужны схема bb.community/1 и адрес репозитория https://…/владелец/имя")
    return data


def facts() -> List[str]:
    """The version and the system: no names, folders, serial numbers or list of programs."""
    commit = _git(ROOT, "rev-parse", "--short", "HEAD") if (ROOT / ".git").exists() else None  # without git the version alone is still true
    system = f"{platform.system()} {platform.release()}"
    if platform.system() == "Windows":
        system += f" (сборка {platform.version().rsplit('.', 1)[-1]})"
    return [f"BuildBible {__version__}, " + (f"из исходников, коммит {commit}" if commit else "установленная программа"),
            f"{system}, {platform.machine()}", f"Python {platform.python_version()}"]


# ---- may an agent ask whether to share ---------------------------------------------------------------------------------

SHARING = "sharing.json"


def _sharing(state_dir: Optional[Path]) -> Path:
    return Path(state_dir or get_default_db_path().parent) / SHARING


def may_offer(state_dir: Optional[Path] = None) -> bool:
    """Whether agents may ask the person, once about a thing, to offer it to everybody. The person turns that off for good."""
    return bool((_read_json(_sharing(state_dir), {}) or {}).get("offer", True))


def set_offer(on: bool, state_dir: Optional[Path] = None) -> None:
    _write_json(_sharing(state_dir), {"offer": bool(on)})


# ---- what is private ----------------------------------------------------------------------------------------------------

class Private(NamedTuple):
    """What this computer knows to be private: (words, what they are replaced with)."""
    folders: Tuple[str, ...] = ()
    projects: Tuple[str, ...] = ()
    people: Tuple[str, ...] = ()


_COMMON = {"user", "users", "admin", "administrator", "root", "owner", "home", "desktop", "buildbible", "studio", "localhost", "пользователь", "админ"}
_ATTACHED = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>|data:[\w/+.-]+;base64,[A-Za-z0-9+/=]+", re.I)
_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:sk|pk|rk)-[\w-]{12,}|\bgh[pousr]_\w{12,}|\bgithub_pat_\w{12,}|\bglpat-[\w-]{12,}|\bhf_\w{12,}|\bxox[a-z]-[\w-]{10,}|\bAKIA[0-9A-Z]{12,}|\bAIza[\w-]{20,}"
    r"|\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?|\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b", re.S)
_NAMED_KEY = re.compile(r"(?i)\b(authorization\s*[:=]\s*(?:bearer|basic)?|bearer|(?:[\w-]*(?:api[_ -]?key|password|passwd|secret|token)|пароль|ключ|токен)\s*[:=])(\s*)[\"']?[^\s\"',;]{4,}")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]{2,}://[^\s<>\"'»)\]]+", re.I)
_LOCAL_URL = re.compile(r"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:[/?#]|$)", re.I)
_PUBLIC_URL = re.compile(r"https://(?:[a-z0-9-]+\.)+(?!(?:local|lan|home|internal|localdomain)\b)[a-z]{2,}(?:/[^\s<>\"'»)\]?#@]*)?(?=[?#\s<>\"'»)\]]|$)", re.I)
_IP = re.compile(r"(?<![\w.])(?!127\.0\.0\.1\b|0\.0\.0\.0\b)(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_HEAD = r"(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/]|/(?:home|Users|mnt|media|root|Volumes|opt|srv)/|~[\\/]|%\w+%[\\/])"
_QUOTED = re.compile(r"([\"'`«“])(" + _HEAD + r"[^\"'`»”\r\n]*)(?=[\"'`»”])")
_PATH = re.compile(r"(?<![\w/\\])" + _HEAD + r"(?:[^\\/:*?\"<>|\r\n]+[\\/])*(?:[^\\/:*?\"<>|\r\n]*?\.\w{1,8}(?!\w)|[^\\/:*?\"<>|\s]*)")
_OURS = re.compile(r"[\\/](?:site-packages[\\/])?(buildbible[\\/](?:core|storage|server|onboarding|services|extensions|tracks|web|snip|\w+\.py).*)$", re.I)


def private(state_dir: Optional[Path]) -> Private:
    """Projects of the Studio, their folders, and whose computer it is."""
    import getpass
    import socket

    folders, projects = [str(Path.home())], []
    people = [Path.home().name, socket.gethostname()]
    try:
        people.append(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass  # an account without a name
    if state_dir is not None and (Path(state_dir) / "buildbible.db").is_file():
        from ..services.project_service import ProjectService
        from ..storage.db import DatabaseManager
        from ..storage.project_store import ProjectStore

        folders.append(str(state_dir))
        for project in ProjectService(ProjectStore(DatabaseManager(Path(state_dir) / "buildbible.db"))).list_projects():
            projects += [project.name, project.id]
            for place in [project.root_path, *(s.uri_or_path for s in project.sources or [])]:
                if place:
                    folders.append(str(place))
                    projects.append(Path(place).name)
    seen = lambda words: tuple(sorted({w.strip() for w in words if w and len(w.strip()) > 2 and w.strip().lower() not in _COMMON}, key=len, reverse=True))
    return Private(tuple(sorted({f for f in folders if len(Path(f).parts) > 1}, key=len, reverse=True)), seen(projects), seen(people))


def scrub(text: str, known: Private = Private()) -> Tuple[str, Dict[str, int]]:
    """The text without what is private, and how many times each kind of it was replaced."""
    counts: Dict[str, int] = {}

    def put(kind: str, words: str) -> str:
        counts[kind] = counts.get(kind, 0) + 1
        return words

    def path(found: str) -> str:
        ours = _OURS.search(found)
        if ours:
            return put("путь на диске", ours.group(1).replace("\\", "/"))  # a line of BuildBible's own code is what the report is for
        ending = re.search(r"\.\w{1,8}$", found)
        return put("путь на диске", "<путь>" + (ending.group() if ending else ""))

    def address(match: "re.Match[str]") -> str:
        found = match.group()
        if _LOCAL_URL.match(found) or found.lower().startswith(community()["repository"].lower()):
            return found
        return put("адрес в сети", "<адрес>")

    text = _ATTACHED.sub(lambda m: put("картинка", "<картинка>"), text)
    text = _NAMED_KEY.sub(lambda m: put(KEY, f"{m.group(1)}{m.group(2)}<ключ>"), text)
    text = _KEY.sub(lambda m: put(KEY, "<ключ>"), text)
    text = _URL.sub(address, text)  # before the mail: a login inside an address looks like one
    text = _MAIL.sub(lambda m: put("почта", "<почта>"), text)
    text = _QUOTED.sub(lambda m: m.group(1) + path(m.group(2)), text)
    for folder in known.folders:  # a known folder may have spaces in its name: the general rule would stop at the first one
        loose = r"[\\/]".join(map(re.escape, re.split(r"[\\/]+", folder.rstrip("\\/"))))
        text = re.sub(r"(?<![\w/\\])" + loose + r"(?![\w])(?:[\\/]+(?:[^\\/:*?\"<>|\r\n]+[\\/])*(?:[^\\/:*?\"<>|\r\n]*?\.\w{1,8}(?!\w)|[^\\/:*?\"<>|\s]*))?",
                      lambda m: path(m.group()), text, flags=re.I)
    text = _PATH.sub(lambda m: path(m.group()), text)
    text = _IP.sub(lambda m: put("адрес в сети", "<адрес>"), text)
    for kind, words, said in (("название проекта", known.projects, "<проект>"), ("имя человека или компьютера", known.people, "<имя>")):
        for word in words:
            text = re.sub(r"(?<!\w)" + re.escape(word) + r"(?!\w)", lambda m, k=kind, w=said: put(k, w), text, flags=re.I)
    return text, counts


def scrub_with_links(text: str, known: Private = Private()) -> Tuple[str, Dict[str, int]]:
    """The same for an answer that is an address to be seen by everybody: public addresses stay as they are, without what
    follows «?» and «#» (an access key may be there); a card of our own page of future tools keeps its name. An address with a
    login, of this computer or of a home network goes."""
    parts, counts, at = [], {}, 0
    card = re.compile(re.escape(community()["future"]) + r"#[a-z0-9-]{1,48}(?![^\s.,;:)\]»])")
    for match in _URL.finditer(text):
        kept = card.match(match.group()) or _PUBLIC_URL.match(match.group())
        if kept:
            parts += [text[at:match.start()], kept.group()]
            at = match.end()
    parts.append(text[at:])
    for i in range(0, len(parts), 2):
        parts[i], found = scrub(parts[i], known)
        for kind, n in found.items():
            counts[kind] = counts.get(kind, 0) + n
    return "".join(parts), counts


# ---- the draft ----------------------------------------------------------------------------------------------------------

def kind_of(name: str) -> Dict[str, Any]:
    kinds = {k["id"]: k for k in community()["kinds"]}
    if name not in kinds:
        raise ValueError(f"Нет такого вида заявки: {name!r}. Есть: {', '.join(kinds)}")
    return kinds[name]


def draft(kind: str, fields: Dict[str, str], title: str = "", state_dir: Optional[Path] = None, known: Optional[Private] = None) -> Dict[str, Any]:
    """{title, parts, body, url, replaced, by_hand, key}: the whole text of a report (``parts`` and the same as one text, ``body``) and
    the address of the form with this text in it.
    ``by_hand``: the text is too long for an address, the person pastes it into the form."""
    form = kind_of(kind)
    names = {f["id"]: f for f in form["fields"]}
    unknown = sorted(set(fields) - set(names))
    if unknown:
        raise ValueError(f"В заявке «{form['title']}» нет полей: {', '.join(unknown)}. Есть: {', '.join(names)}")
    if sum(len(v or "") for v in fields.values()) + len(title) > MOST:
        raise ValueError(f"Текст заявки длиннее {MOST} знаков: оставьте главное, журнал приложите файлом после проверки.")
    known = private(state_dir) if known is None else known
    counts: Dict[str, int] = {}

    def clean(words: str, link: bool = False) -> str:
        done, found = (scrub_with_links if link else scrub)((words or "").replace("\r\n", "\n").strip(), known)
        for what, n in found.items():
            counts[what] = counts.get(what, 0) + n
        return done

    said = {key: clean(fields.get(key, ""), bool(field.get("link"))) for key, field in names.items()}
    missing = [f["title"] for f in form["fields"] if f.get("required") and not said[f["id"]]]
    first = next((line.strip() for line in said[form["fields"][0]["id"]].split("\n") if line.strip()), "")
    head = clean(title) or (first if len(first) <= 80 else first[:79].rsplit(" ", 1)[0] + "…")
    taking = community()["in_work"]
    if head and form["id"] == taking["kind"] and not head.startswith(taking["prefix"].strip()):
        head = taking["prefix"] + head
    about = "" if form.get("short") else "\n".join(facts())   # who takes a thing says nothing of the computer
    parts = [{"title": names[key]["title"], "text": words} for key, words in said.items() if words] + ([{"title": "Версия и система", "text": about}] if about else [])
    body = "\n\n".join(f"### {p['title']}\n\n{p['text']}" for p in parts)
    base, system = f"{community()['repository']}/issues/new?", ({FACTS: about} if about else {})
    url = base + urlencode({"template": form["template"], "title": head, **{k: v for k, v in said.items() if v}, **system})
    long = len(url) > URL_LIMIT
    if long:
        url = base + urlencode({"template": form["template"], "title": head, **system})
    return {"kind": form["id"], "title": head, "parts": parts, "body": body, "url": url, "by_hand": long, "missing": missing,
            "replaced": [{"what": what, "count": n} for what, n in counts.items()], "key": KEY_SEEN if counts.get(KEY) else "",
            "check": CHECK_YOURSELF}


def text(told: Dict[str, Any]) -> str:
    """The draft as an agent shows it to the person: the report whole, then what was taken out of it."""
    lines = [f"# {told['title']}", "", told["body"], "", "-" * 60]
    if told["missing"]:
        lines.append("НЕ ХВАТАЕТ: " + ", ".join(told["missing"]))
    lines.append("Убрано личное: " + (", ".join(f"{r['what']} ({r['count']})" for r in told["replaced"]) or "ничего не нашлось"))
    if told["key"]:
        lines.append(told["key"])
    lines += [told["check"], "", "Ничего не отправлено. Ссылка ниже открывает форму" + (" (текст длинный: вставьте его сами)" if told["by_hand"] else " с этим текстом")
              + ". Открывайте её только после согласия человека:", told["url"]]
    return "\n".join(lines)


def main(kind: str, file: str, title: str, state_dir: Optional[Path], as_json: bool = False, body: str = "") -> int:
    """``file``: JSON {field: text}, or plain text for the first field; «-» reads the standard input. ``body``: a file that gets
    the text of the report alone, the one that is sent."""
    raw = sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8-sig")
    try:
        fields = json.loads(raw)
    except ValueError:
        fields = None
    if not isinstance(fields, dict):
        fields = {kind_of(kind)["fields"][0]["id"]: raw}
    told = draft(kind, {str(k): str(v) for k, v in fields.items()}, title, state_dir)
    if body:
        Path(body).write_text(told["body"] + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(told, ensure_ascii=False, indent=2) if as_json else text(told))
    return 1 if told["missing"] else 0
