"""«buildbible tool-check <folder>»: is a tool made for BuildBible whole and will the Studio take it.

The folder is loaded as the Studio loads it, but with an empty state folder that is thrown away: the owner's Studio and
projects are not touched. Then the parts a person and an agent will need are looked at: words, a place in the menu, an
icon, a memo, a page that the Studio's own rules for pages allow. Nothing of the tool is run except its registration.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from . import jobs, tool_guides

WEB = Path(__file__).resolve().parents[1] / "web"
PAGE_TEXT = {".html", ".js", ".mjs", ".css"}
# What the Studio refuses to run or load in a page of a tool (server/security.py), found before a person sees an empty screen.
RULES: Tuple[Tuple[str, str, str], ...] = (
    (r"<script(?![^>]*\bsrc=)[^>]*>\s*\S", ".html", "скрипт внутри страницы: Студия его не выполнит, вынесите его в отдельный файл"),
    (r"<[a-z][^>]*\son[a-z]+\s*=", ".html", "обработчик в разметке (onclick и подобные): Студия его не выполнит"),
    (r"""(?:src|href)\s*=\s*["'](?:https?:)?//|@import\s+(?:url\()?["']?(?:https?:)?//|url\(\s*["']?(?:https?:)?//|\bfrom\s+["']https?://|import\(\s*["']https?://""",
     "", "файл берётся из интернета: положите его рядом со страницей"),
    (r"""\bfetch\(\s*["'`]https?://|new\s+(?:WebSocket|EventSource)\(\s*["'`](?:https?|wss?)://""", "", "страница обращается в сеть: Студия это запрещает"),
    (r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)|insertAdjacentHTML\(|document\.write\(", "", "разметка собирается из строк: ставьте текст через el() или textContent"),
)


def groups() -> List[str]:
    """What a tool may say its place is: the kinds that lie on the shelves of the menu."""
    text = (WEB / "tool-cards.js").read_text(encoding="utf-8").partition("const SHELVES")[2].partition(";")[0]
    return [kind for shelf in re.findall(r"\{([^}]*)\}", text) for kind in re.findall(r"([a-z]+): '", shelf)]


def icons() -> List[str]:
    text = (WEB / "icons.js").read_text(encoding="utf-8").partition("const P = {")[2].partition("\n  };")[0]
    return re.findall(r"(?:^|[\s,])'?([a-z][a-z-]*)'?: 'M", text)


def classes(css: str) -> Set[str]:
    """Names of classes a style sheet speaks of. ``is-…`` is a state of something: such words are shared on purpose."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors = (s.rpartition(";")[2].strip() for s in re.findall(r"([^{}]+)\{", css))
    return {n for s in selectors if not s.startswith("@") for n in re.findall(r"\.([a-z_][\w-]*)", s, re.I) if not n.startswith("is-")}


def taken_classes() -> Set[str]:
    """What the look of the Studio itself is made of; the parts of the kit are for pages to use and to adjust."""
    return classes((WEB / "studio.css").read_text(encoding="utf-8")) - classes((WEB / "kit" / "kit.css").read_text(encoding="utf-8"))


def _page(tool: jobs.Tool) -> List[str]:
    root, found = Path(tool.ui_dir), []
    if jobs._tool_ui_url(tool) is None:
        return [f"страницы {tool.ui_entry} нет в папке {root.name}"]
    taken = taken_classes() if "/static/studio.css" in (root / tool.ui_entry).read_text(encoding="utf-8", errors="replace") else set()
    for file in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = file.relative_to(root).as_posix()
        if file.suffix.lower() not in jobs.PAGE_FILES:
            found.append(f"{rel}: файлы {file.suffix or 'без расширения'} Студия странице не отдаёт")
        if file.suffix.lower() in PAGE_TEXT:
            text = file.read_text(encoding="utf-8", errors="replace")
            found += [f"{rel}: {words}" for look, ending, words in RULES
                      if (not ending or rel.endswith(ending)) and re.search(look, text, re.I)]
            if file.suffix.lower() == ".css" and (same := sorted(classes(text) & taken)):
                found.append(f"{rel}: имена {', '.join('.' + n for n in same)} уже заняты общим видом Студии (studio.css), он исказит страницу. "
                             "Начните свои классы с другой приставки")
    return found


def _tool(tool: jobs.Tool) -> List[str]:
    found = []
    if not tool.about:
        found.append("нет описания (about): человек не поймёт, зачем этот пункт меню")
    if not tool.group:
        found.append(f"не названо место в меню (group). Есть: {', '.join(groups())}")
    elif tool.group not in groups():
        found.append(f"места в меню {tool.group!r} нет. Есть: {', '.join(groups())}")
    if not tool.icon:
        found.append("не назван значок (icon). Есть: " + ", ".join(icons()))
    elif tool.icon not in icons():
        found.append(f"значка {tool.icon!r} нет. Есть: {', '.join(icons())}")
    guide = Path(tool.guide) if tool.guide else None
    if guide is None or not guide.is_file():
        found.append("нет памятки агенту (guide): агент увидит только описание")
    elif len(guide.read_text(encoding="utf-8").strip()) < 200:
        found.append("памятка агенту пустая: нужен порядок работы, как проверить результат и чего не делать")
    missing = [o for o in tool.operations if o not in jobs.OPERATIONS]
    if missing:
        found.append(f"операций нет: {', '.join(missing)}")
    if tool.action_fn is not None and not tool.agent_actions:
        found.append("у экрана есть действия, но агенту не открыто ни одного (agent_actions). Если так и задумано, скажите об этом в памятке")
    return found + (_page(tool) if tool.ui_dir else [])


def _operation(operation: jobs.Operation) -> List[str]:
    names = [*operation.inputs, *operation.optional, *operation.outputs, *operation.extra_outputs]
    silent = [n for n in dict.fromkeys(names) if n not in operation.labels]
    params = operation.params.model_json_schema().get("properties") or {}
    untitled = [n for n, field in operation.params.model_fields.items() if not field.title]
    return [words for words, wrong in (
        ("нет описания (about)", not operation.about),
        (f"входы и выходы без подписей (labels): {', '.join(silent)}", silent),
        (f"настройки без подписей (Field(title=…)): {', '.join(untitled)}", params and untitled),
        ("новые файлы из входа помечаются derives=True, иначе Студия предложит заменить ими исходник", not operation.derives and operation.outputs),
    ) if wrong]


def check(folder: Path) -> Dict[str, Any]:
    """{tools, operations, problems, advice, memo}: ``problems`` keep the tool from working, ``advice`` makes it worse to use,
    ``memo`` is what an agent reads before it works with the tool."""
    folder = Path(folder).resolve()
    told: Dict[str, Any] = {"folder": str(folder), "tools": [], "operations": [], "problems": [], "advice": [], "memo": []}
    with tempfile.TemporaryDirectory(prefix="bb-tool-check-", ignore_cleanup_errors=True) as state:
        jobs.load_operations(Path(state))
        try:
            jobs.register_plugin_path(Path(state), folder)
        except ValueError as exc:
            told["problems"].append(str(exc))
            return told
        given = jobs._modules_of(folder, jobs._registered(Path(state))[0]["module"])
        mine = [key for key, module in jobs._OWNER.items() if module in given]
        problem = jobs.list_plugins(Path(state))[0]["problem"]
        if problem:
            told["problems"].append(f"не загрузился: {problem}")
        for kind, name in mine:
            thing = (jobs.TOOLS if kind == "tool" else jobs.OPERATIONS).get(name)
            told["tools" if kind == "tool" else "operations"].append({"id": name, "title": thing.title})
            if kind == "tool":
                told["memo"].append(tool_guides.memo(tool_guides.of(thing), Path(state)))
            for words in _tool(thing) if kind == "tool" else _operation(thing):
                blocks = any(words.endswith(rule[2]) for rule in RULES) or words.startswith(("страницы ", "операций нет"))
                told["problems" if blocks else "advice"].append(f"{'инструмент' if kind == 'tool' else 'операция'} {name}: {words}")
        if not told["tools"] and not problem:
            told["problems"].append("модуль загрузился, но не завёл ни одного инструмента: нужен jobs.register_tool(…) внутри configure()")
        jobs.forget_plugin_path(Path(state), folder)
    return told


def text(told: Dict[str, Any], memo: bool = False) -> str:
    lines = [f"Инструмент «{t['title']}» ({t['id']})" for t in told["tools"]] + [f"Операция «{o['title']}» ({o['id']})" for o in told["operations"]]
    lines += [f"НЕ ГОДИТСЯ  {p}" for p in told["problems"]] + [f"ДОДЕЛАТЬ  {a}" for a in told["advice"]]
    if memo:
        lines += [f"\n----- так инструмент видит агент -----\n{words}\n-----\n" for words in told["memo"]]
    lines.append("Студия его не возьмёт." if told["problems"] else "Студия его возьмёт, но есть что доделать." if told["advice"]
                 else "Всё на месте. Осталось открыть его в Студии и посмотреть глазами.")
    return "\n".join(lines)
