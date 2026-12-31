"""«Памятка агенту»: what a tool of BuildBible is and how to work with it, told to an agent that sees it for the first time.

A memo has three parts. The text that comes with the tool (``Tool.guide``), the owner's own words about the tool, for every project and for one project,
and what an agent may do there: the tool's operations and the actions it opened to agents (``Tool.agent_actions``).
Only the owner writes the words; an agent reads them first, and they outweigh the shipped text.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from ..storage.safe_io import atomic_update_file_cas
from . import engines, jobs

WORKBENCH_GUIDES = Path(__file__).resolve().parents[1] / "extensions" / "workbench" / "guides"
NOTE_LIMIT = 12_000  # every agent that comes to the tool reads the words whole
ANSWER_LIMIT = 60_000
EVERYWHERE, PROJECT = "everywhere", "project"


class Entry(NamedTuple):
    id: str
    title: str
    about: str
    guide: str
    tool: Optional[jobs.Tool]
    operations: Tuple[str, ...] = ()


def _shipped(path: Optional[Path]) -> str:
    if path is None or not Path(path).is_file():
        return ""
    return Path(path).read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def installed_guide(tool_id: str = "") -> str:
    """Offline reference. Never resolve a user path, load plugins or read a profile."""
    files = {path.stem: path for path in sorted(WORKBENCH_GUIDES.glob("*.md"))}
    if not files:
        raise ValueError("В установке нет встроенных памяток. Проверь комплектность пакета BuildBible.")
    if tool_id:
        if tool_id not in files:
            raise ValueError(f"Нет встроенной памятки {tool_id!r}. Список — buildbible guide")
        body = _shipped(files[tool_id])
    else:
        lines = []
        for key, path in sorted(files.items()):
            title = _shipped(path).partition("\n")[0].removeprefix("# ")
            lines.append(f"{key}  {title}")
        body = "\n".join(lines)
    return "\n".join([
        "Встроенные памятки BuildBible · без подключения к проекту",
        "Справка не даёт прав на запуск. Состав проекта, заметки владельца и доступность команд могут отличаться.",
        f"Открыть памятку — buildbible guide <id>. Пример — buildbible guide {min(files)}",
        "В MCP вызови agent_entry() и следуй tool_guide своего подключения.",
        "Если уже есть локальный профиль, выполни buildbible agent-entry --agent <имя>.",
        "", body,
    ])


def _tool_body(path: Optional[Path], title: str) -> str:
    # The live memo already has the registered title and description.
    text = _shipped(path)
    head, _, rest = text.partition("\n")
    if path and head.startswith("# ") and (Path(path).parent == WORKBENCH_GUIDES or head[2:].strip() == title):
        return rest.lstrip()
    return text


def entries(companion: Path) -> List[Entry]:
    """Every tool an agent of this project can be sent to, in the order they are registered."""
    product = jobs.product_of(companion)
    found = []
    for tool in jobs.TOOLS.values():
        if jobs.belongs(tool, product) and getattr(tool, "listed", True):  # an unlisted one is a part of another's screen
            found.append(of(tool))
    return found


def of(tool: jobs.Tool) -> Entry:
    return Entry(tool.id, tool.title, tool.about, _tool_body(getattr(tool, "guide", None), tool.title), tool, (*tool.operations, *getattr(tool, "agent_operations", ())))


def entry(companion: Path, tool_id: str) -> Entry:
    known = entries(companion)
    for one in known:
        if one.id == tool_id:
            return one
    raise FileNotFoundError(f"Инструмента {tool_id!r} у проекта нет. Есть: " + ", ".join(e.id for e in known))


# ---- the owner's words -----------------------------------------------------------------------------------

def _note_file(scope: str, tool_id: str, state: Optional[Path], companion: Path) -> Path:
    if not jobs.ASSET_ID.match(tool_id):
        raise ValueError(f"Bad tool id: {tool_id!r}")
    if scope == PROJECT:
        return Path(companion) / "onboarding" / "tool_notes" / f"{tool_id}.md"
    if scope != EVERYWHERE:
        raise ValueError(f"Нет такой области памятки: {scope!r}")
    if state is None:
        raise ValueError("Папка состояния Студии не задана")
    return Path(state) / "workbench" / "tool_notes" / f"{tool_id}.md"


def note(scope: str, tool_id: str, state: Optional[Path], companion: Path) -> Dict[str, str]:
    """The words and the hash of what is on disk: a save made from an older text is refused."""
    if scope == EVERYWHERE and state is None:
        return {"text": "", "sha": ""}
    path = _note_file(scope, tool_id, state, companion)
    if not path.is_file():
        return {"text": "", "sha": ""}
    raw = path.read_bytes()
    return {"text": raw.decode("utf-8", errors="replace").replace("\r\n", "\n").strip(), "sha": hashlib.sha256(raw).hexdigest()}


def save_note(scope: str, tool_id: str, text: str, expected: str, state: Optional[Path], companion: Path) -> Dict[str, str]:
    """Owner only. ``expected`` is the hash the text was read with; an empty text takes the words away."""
    entry(companion, tool_id)
    text = (text or "").replace("\r\n", "\n").strip()
    if len(text) > NOTE_LIMIT:
        raise ValueError(f"Памятка — до {NOTE_LIMIT} символов, сейчас {len(text)}")
    data = (text + "\n").encode("utf-8") if text else b""
    sha = atomic_update_file_cas(_note_file(scope, tool_id, state, companion), lambda _: data, expected)
    return {"text": text, "sha": sha}


# ---- what an agent reads ---------------------------------------------------------------------------------

def _operation_ids(one: Entry) -> List[str]:
    return [name for name in dict.fromkeys(one.operations) if name in jobs.OPERATIONS]


def view(companion: Path, tool_id: str, state: Optional[Path]) -> Dict[str, Any]:
    """The memo in parts, for the Studio's window."""
    one = entry(companion, tool_id)
    return {"tool": one.id, "title": one.title, "about": one.about, "guide": one.guide,
            "notes": {scope: note(scope, one.id, state, companion) for scope in (EVERYWHERE, PROJECT)},
            "operations": [{"id": name, "title": jobs.OPERATIONS[name].title} for name in _operation_ids(one)],
            "actions": [{"name": name, "about": _action_text(action)} for name, action in _actions(one).items()],
            "limit": NOTE_LIMIT}


def _actions(one: Entry) -> Dict[str, jobs.AgentAction]:
    return dict(getattr(one.tool, "agent_actions", None) or {})


def _action_text(action: jobs.AgentAction) -> str:
    if not action.fields:
        return action.about
    return action.about.rstrip(". ") + ". Поля: " + "; ".join(f"{name} — {what}" for name, what in action.fields.items())


def _param_line(name: str, spec: Dict[str, Any], defs: Dict[str, Any]) -> str:
    if "$ref" in spec:
        spec = {**defs.get(str(spec["$ref"]).rsplit("/", 1)[-1], {}), **spec}
    variants = [v for v in spec.get("anyOf") or [spec] if v.get("type") != "null"]
    choices = [c for v in variants for c in (v.get("enum") or ([v["const"]] if "const" in v else []))]
    named = spec.get("enum_titles") or {}
    kind = " | ".join(json.dumps(c, ensure_ascii=False) + (f" ({named[c]})" if c in named else "") for c in choices) or "/".join(str(v.get("type", "?")) for v in variants)
    low = next((v[k] for v in variants for k in ("minimum", "exclusiveMinimum") if k in v), None)
    high = next((v[k] for v in variants for k in ("maximum", "exclusiveMaximum") if k in v), None)
    if low is not None or high is not None:
        kind += f" {'' if low is None else low}…{'' if high is None else high}"
    if spec.get("default") is not None:
        kind += f", по умолчанию {json.dumps(spec['default'], ensure_ascii=False)}"
    said = " — ".join(x for x in (spec.get("title"), spec.get("description")) if x)
    return f"    {name}: {kind}" + (f". {said}" if said else "")


def _operation_text(name: str, state: Optional[Path], whole: bool = False) -> List[str]:
    """What an operation takes and gives; ``whole`` — with every parameter and the engines it can run on."""
    item = jobs.describe_operation(jobs.OPERATIONS[name])
    label = item["labels"].get
    inputs = [f"{i} ({label(i)})" if label(i) else i for i in [*item["inputs"], *(o for o in item["optional"] if o not in item["inputs"])]]
    outputs = [(f"{o} ({label(o)})" if label(o) else o) + rare for more, rare in ((item["outputs"], ""), (item.get("extra_outputs", ()), " — не всегда")) for o in more]
    lines = [f"- {item['id']} «{item['title']}». {item['about']}".rstrip()]
    if item["problem"]:
        lines.append(f"  СЕЙЧАС НЕ ЗАПУСТИТЬ: {item['problem']}")
    lines.append(f"  входы: {'; '.join(inputs) or 'нет'}")
    lines.append(f"  результат: {'; '.join(outputs) or 'нет'}" + ("" if item["derives"] else " (применяет владелец)"))
    if not whole:
        return lines
    ways = engines.engines_of(name)
    if ways:
        lines.append("  движки (параметр engine):")
        for way in ways:
            trouble, price = engines.engine_problem(way, state), engines.paid(way)
            lines.append(f"    {way.id} «{way.title}». {way.about}" + (f" ПЛАТНО: {price}" if price else "")
                         + (f" СЕЙЧАС НЕ ЗАПУСТИТЬ: {trouble}" if trouble else ""))
    params = item["params"].get("properties") or {}
    if params:
        lines.append("  параметры:")
        lines += [_param_line(key, spec, item["params"].get("$defs") or {}) for key, spec in params.items()]
    return lines


def help_text(companion: Path, state: Optional[Path], tool_id: str = "", operation: str = "") -> str:
    """What ``tool_help`` answers: the list of tools, the memo of one, or everything about one operation."""
    if tool_id:
        return told(companion, tool_id, state, operation)
    if operation:
        if operation not in jobs.OPERATIONS or not jobs.belongs(jobs.OPERATIONS[operation], jobs.product_of(companion)):
            raise ValueError(f"Операции {operation!r} у проекта нет")
        return "\n".join(_operation_text(operation, state, whole=True))
    return catalogue(companion, state)


def catalogue(companion: Path, state: Optional[Path]) -> str:
    """One line for a tool, for an agent that does not know yet where to go."""
    lines = ["Инструменты BuildBible. Перед работой с любым из них прочитай его памятку: tool_help(tool=<id>)."]
    for one in entries(companion):
        told = any(note(scope, one.id, state, companion)["text"] for scope in (EVERYWHERE, PROJECT))
        lines.append(f"{one.id} «{one.title}» — {one.about}" + (" [есть слова владельца]" if told else ""))
    product, covered = jobs.product_of(companion), {name for one in entries(companion) for name in _operation_ids(one)}
    lone = [o for o in jobs.OPERATIONS.values() if o.id not in covered and o.version is None and jobs.belongs(o, product)]
    if lone:
        lines.append("Операции без своего экрана, подробно — tool_help(operation=<id>): " + "; ".join(f"{o.id} «{o.title}»" for o in lone))
    return "\n".join(lines)


def told(companion: Path, tool_id: str, state: Optional[Path], operation: str = "") -> str:
    """The memo of one tool as an agent reads it; with ``operation`` — everything about that operation of the tool."""
    one = entry(companion, tool_id)
    if operation:
        if operation not in _operation_ids(one):
            raise ValueError(f"У «{one.id}» нет операции {operation!r}. Есть: {', '.join(_operation_ids(one)) or 'ни одной'}")
        return "\n".join(_operation_text(operation, state, whole=True))
    return memo(one, state, [(name, note(scope, one.id, state, companion)["text"])
                             for scope, name in ((EVERYWHERE, "для всех проектов"), (PROJECT, "для этого проекта"))])


def memo(one: Entry, state: Optional[Path], words: Sequence[Tuple[str, str]] = ()) -> str:
    """The whole memo; ``words`` — the owner's own, [(where they hold, text)]."""
    parts = [f"# {one.title} ({one.id})", one.about]
    if any(text for _, text in words):
        parts.append("## Слова владельца\nОни важнее остального текста памятки; слова для этого проекта важнее общих.")
        parts += [f"### {name.capitalize()}\n{text}" for name, text in words if text]
    if one.guide:
        parts.append(one.guide)
    operations = _operation_ids(one)
    if operations:
        text = ["## Операции", "Запуск: start_job(operation, inputs, params), дальше job_status. Вход — ассет вида имя@sha256: "
                "import_asset берёт в работу файл проекта, keep_output оставляет результат задания. Файл из карточки вещи идёт на "
                "вход как есть: pack:<вещь>@<версия>/<файл>, имена называет thing_package. Результат, который относится к вещи, "
                "сдавай save_package: он придёт владельцу дублем шага, и его увидят остальные инструменты.",
                f"Параметры и движки операции: tool_help(tool={one.id}, operation=<id>)."]
        for name in operations:
            text += _operation_text(name, state)
        parts.append("\n".join(text))
    actions = _actions(one)
    if actions:
        parts.append("\n".join(["## Действия", "Вызов: use_tool(tool, action, payload). Проект и имя агента подставляются сами.",
                                *(f"- {name} — {_action_text(action)}" for name, action in actions.items())]))
    if not (operations or actions or one.guide):
        parts.append("Своих команд для агента у этого инструмента нет: владелец работает в нём на экране Студии.")
    return "\n\n".join(p for p in parts if p)


# ---- what an agent does ----------------------------------------------------------------------------------

def _filled(value: Any) -> Any:
    """The answer without its empty fields: a list of a hundred files is mostly those."""
    if isinstance(value, dict):
        kept = {k: _filled(v) for k, v in value.items()}
        return {k: v for k, v in kept.items() if v is not None and v != "" and v != [] and v != {}}
    if isinstance(value, list):
        return [_filled(v) for v in value]
    return value


def project_id(companion: Path, state: Optional[Path]) -> str:
    """The project of this companion in the Studio's list; a manifest that names another one's id is refused."""
    from ..services.project_service import ProjectService
    from ..storage.db import DatabaseManager
    from ..storage.project_store import ProjectStore

    if state is None or not (Path(state) / "buildbible.db").is_file():
        raise ValueError("Студия на этом компьютере ещё не запускалась: списка проектов нет")
    companion = Path(companion).resolve()
    pid = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8-sig")).get("id")
    listed = ProjectService(ProjectStore(DatabaseManager(Path(state) / "buildbible.db"))).list_projects()
    if not any(p.id == pid and Path(p.root_path).resolve() == companion for p in listed):
        raise ValueError(f"Проекта {pid!r} нет в списке Студии")
    return pid


def use(companion: Path, agent: str, tool_id: str, action: str, payload: Optional[Dict[str, Any]], state: Optional[Path]) -> str:
    """Do one of the actions the tool opened to agents, for this project only and in this agent's name."""
    actions = _actions(entry(companion, tool_id))
    allowed = actions.get(action)
    if allowed is None:
        raise ValueError(f"У «{tool_id}» нет действия {action!r} для агента. " + (f"Есть: {', '.join(actions)}" if actions else "Действий для агента у него нет"))
    sent = dict(payload or {})
    unknown = sorted(set(sent) - set(allowed.fields) - {allowed.project, allowed.author})
    if unknown:
        raise ValueError(f"У действия {action} нет полей: {', '.join(unknown)}. " + (f"Есть: {', '.join(allowed.fields)}" if allowed.fields else "Полей у него нет"))
    pid = project_id(companion, state)
    if sent.get(allowed.project, pid) != pid:
        raise ValueError("Этот сервер работает только со своим проектом")
    sent[allowed.project] = pid
    if allowed.author:
        sent[allowed.author] = agent
    if allowed.check:
        allowed.check(state, sent)
    answer = jobs.tool_action(tool_id, action, sent, state)
    text = json.dumps(_filled(allowed.view(answer, sent) if allowed.view else answer), ensure_ascii=False, separators=(",", ":"))
    if len(text) > ANSWER_LIMIT:
        raise ValueError(f"Ответ слишком длинный ({len(text)} символов). {allowed.narrow or 'Попроси меньше.'}")
    return text
