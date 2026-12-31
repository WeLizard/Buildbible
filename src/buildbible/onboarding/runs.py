"""The owner gives work to an agent from the Studio; BuildBible runs it and shows what it does (A.2).

One loop, one journal:

* The owner picks an item (task, project question, route stage, "verify the stages passed by my
  word", or a free request), adds a note and decides whether the agent may change the product's
  files. Only these choices come from the request. The program, its arguments, tools, permission
  mode and limits come from data (``catalog/agent_runners.json``); this module knows formats and
  placeholders, not products.
* The agent runs without a window in the product folder, with the project's BuildBible MCP server
  from a config written into the run folder (no global client settings are touched). Everything it
  streams lands in ``<companion>/runs/<run>/events.jsonl``; the Studio reads it back as a
  conversation in plain words.
* Results land where they belong through the existing services: the agent hands in through MCP
  (``report_result``, ``submit_stage``, ``report_said_stage``) and asks the owner through
  ``ask_owner``. The owner's answer can continue the same conversation (``resume``).
* One run per project at a time. Stopping kills the whole process tree (``proctree``); so does
  the Studio's shutdown.
"""
from __future__ import annotations

import atexit
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import changes as ch
from . import questions
from .proctree import Tree

REPO = Path(__file__).resolve().parents[3]
CATALOG = REPO / "catalog" / "agent_runners.json"
FORMATS = ("stream_json", "exec_jsonl")
MCP_CONFIGS = ("json_file", "toml_overrides")
PLACEHOLDERS = {"mcp_config", "permission_mode", "builtin_tools", "allowed_tools", "denied_tools", "max_turns",
                "model", "session_id", "sandbox", "mcp_command_json", "mcp_args_json", "mcp_env_toml"}
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
RUN_ID = re.compile(r"^r-\d{8}-\d{6}-[0-9a-f]{6}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{6,100}$")
# Arguments of a .cmd/.bat launcher pass through cmd.exe: only plain characters are allowed there.
CMD_SAFE = re.compile(r"^[\w .:\\/=,*()@+\-\[\]{}\"]*$")
SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE", re.I)

ITEM_KINDS = {"task": "задача", "question": "вопрос проекта", "stage": "этап маршрута",
              "verify": "сверка этапов со слов владельца", "place": "раскладка задач по этапам", "free": "поручение",
              "duty": "дежурство"}
STATUS_TEXT = {"running": "работает", "finished": "закончил", "failed": "не выполнено",
               "cancelled": "остановлен владельцем", "interrupted": "прерван: Студия была остановлена"}
NOTE_LIMIT = 8000
EVENTS_LIMIT = 30 * 1024 * 1024
STDERR_LIMIT = 256 * 1024
# A run that failed because its program is not signed in. The words of the agents' own messages.
AUTH_ERROR = re.compile(r"authenticat|\boauth\b|unauthori[sz]ed|\b401\b|not logged in|\blog ?in required|please log ?in"
                        r"|run /login|invalid api key|\bsign(?:ed)? ?in\b", re.I)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- Sign-in of a command-line agent: one per computer, not per project ------------------------------
# A runner starts a program with a sign-in of its own (apart from the desktop application). BuildBible
# cannot ask the program whether it is signed in without starting it; it remembers what the last run
# said: failed with a sign-in error -> «нет входа», finished -> signed in.
def _signin_file() -> Path:
    from .machine_lock import state_dir  # lazy: the state dir follows BUILDBIBLE_STATE_DIR
    return state_dir() / "machine" / "agent_signin.json"


def signin_state() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_signin_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _signin_mark(status: str, error: Optional[str]) -> Optional[Dict[str, Any]]:
    """What a finished run says about the sign-in; None when it says nothing (stopped, other failure)."""
    if status == "finished":
        return {"signed_out": False}
    if status == "failed" and AUTH_ERROR.search(error or ""):
        return {"signed_out": True, "error": _short(error or "", 200)}
    return None


def _note_signin(runner_id: str, status: str, error: Optional[str]) -> None:
    mark = _signin_mark(status, error)
    if mark is None:
        return
    data = signin_state()
    data[runner_id] = {**mark, "at": _now()}
    try:
        ch._write_json(_signin_file(), data)
    except OSError:
        pass


def signin_view(project_runs: Iterable[Dict[str, Any]] = ()) -> Dict[str, Dict[str, Any]]:
    """The newest word on each runner's sign-in: the computer's record, or a run of this project
    that finished later (runs made before the record existed count too)."""
    marks = dict(signin_state())
    for run in project_runs:
        rid, at = run.get("runner"), run.get("finished_at")
        if not isinstance(rid, str) or not isinstance(at, str):
            continue
        mark = _signin_mark(str(run.get("status", "")), run.get("error"))
        if mark is not None and (rid not in marks or str(marks[rid].get("at", "")) < at):
            marks[rid] = {**mark, "at": at}
    return marks


class RunBusy(RuntimeError):
    """Another run of this project is still working."""


# ---- Data: which agent clients can be started and how ------------------------------------------

def catalog_path() -> Path:
    # Tests and sandboxes point this at their own file (a fake client), like BUILDBIBLE_AGENT_HOME.
    value = os.environ.get("BUILDBIBLE_AGENT_RUNNERS")
    return Path(value) if value else CATALOG


def _strings(value: Any, what: str) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v and len(v) < 400
                                              and not any(ord(c) < 32 for c in v) for v in value):
        raise ValueError(f"{what}: нужен список непустых строк")
    return value


def _check_template(arg: Any, rid: str) -> None:
    group = arg if isinstance(arg, list) else [arg]
    if not group or not all(isinstance(a, str) and not any(ord(c) < 32 for c in a) for a in group):
        raise ValueError(f"Агент {rid}: аргумент должен быть строкой или списком строк")
    unknown = {name for a in group for name in PLACEHOLDER.findall(a)} - PLACEHOLDERS
    if unknown:
        raise ValueError(f"Агент {rid}: неизвестные подстановки {sorted(unknown)}")


def _validate_runner(r: Any) -> Dict[str, Any]:
    if not isinstance(r, dict):
        raise ValueError("Описание агента должно быть объектом")
    rid = ch._check_name("runner", r.get("id", ""))
    ch._check_name("agent", r.get("agent", ""))
    if not isinstance(r.get("program"), str) or not r["program"].strip():
        raise ValueError(f"Агент {rid}: не указана программа")
    if r.get("format") not in FORMATS:
        raise ValueError(f"Агент {rid}: формат вывода должен быть одним из {FORMATS}")
    if r.get("mcp_config") not in MCP_CONFIGS:
        raise ValueError(f"Агент {rid}: способ подключения MCP должен быть одним из {MCP_CONFIGS}")
    if r.get("prompt", "stdin") != "stdin":
        raise ValueError(f"Агент {rid}: поручение передаётся только через stdin")
    if not isinstance(r.get("argv"), list) or not r["argv"]:
        raise ValueError(f"Агент {rid}: нет аргументов")
    for arg in r["argv"]:
        _check_template(arg, rid)
    for key, low, high in (("max_turns", 1, 500), ("max_seconds", 1, 4 * 3600)):
        if not isinstance(r.get(key), int) or not low <= r[key] <= high:
            raise ValueError(f"Агент {rid}: {key} от {low} до {high}")
    if r.get("env_unset"):
        _strings(r["env_unset"], f"{rid}.env_unset")
    modes = r.get("modes")
    if not isinstance(modes, dict) or set(modes) != {"read", "edit"}:
        raise ValueError(f"Агент {rid}: нужны режимы read и edit")
    for name, mode in modes.items():
        if not isinstance(mode, dict):
            raise ValueError(f"Агент {rid}: режим {name} должен быть объектом")
        for key in ("builtin_tools", "allowed", "denied"):
            if key in mode:
                _strings(mode[key], f"{rid}.{name}.{key}")
        for key in ("permission_mode", "sandbox", "about"):
            if key in mode and (not isinstance(mode[key], str) or len(mode[key]) > 400):
                raise ValueError(f"Агент {rid}: {name}.{key} должен быть строкой")
        if mode.get("permission_mode", "").lower() in ("bypasspermissions",):
            raise ValueError(f"Агент {rid}: режим без проверки разрешений не допускается")
    flat = " ".join(a if isinstance(a, str) else " ".join(a) for a in r["argv"])
    if "dangerously" in flat or "bypassPermissions" in flat:
        raise ValueError(f"Агент {rid}: запуск без проверки разрешений не допускается")
    return r


def load_catalog(path: Optional[Path] = None) -> Dict[str, Any]:
    path = Path(path) if path else catalog_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != "bb.agent_runners/1":
        raise ValueError(f"{path}: неизвестная схема каталога агентов")
    runners = [_validate_runner(r) for r in data.get("runners", [])]
    ids = [r["id"] for r in runners]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: повторяются id агентов")
    words = data.get("tool_words") or {}
    if not isinstance(words, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in words.items()):
        raise ValueError(f"{path}: tool_words — словарь строк")
    files = data.get("tool_files") or {}
    if not isinstance(files, dict):
        raise ValueError(f"{path}: tool_files — словарь")
    files = {k: v for k, v in files.items() if k != "about"}
    for name, spec in files.items():
        if (not isinstance(spec, dict) or spec.get("use") not in ("read", "changed")
                or not isinstance(spec.get("args"), list) or not all(isinstance(a, str) for a in spec["args"])):
            raise ValueError(f"{path}: tool_files.{name} — use read|changed и список args")
    return {"runners": {r["id"]: r for r in runners}, "tool_words": words, "tool_files": files}


def program_path(runner: Dict[str, Any]) -> Optional[str]:
    from .agent_setup import find_client  # the same lookup as connecting an agent (fake bin dir in tests)
    program = runner["program"]
    if os.path.isabs(program):
        return program if Path(program).is_file() else None
    return find_client(program)


def runners_view(project_runs: Iterable[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    try:
        cat = load_catalog()
    except (OSError, ValueError) as exc:
        return [{"id": None, "error": str(exc)}]
    signin = signin_view(project_runs)
    out = lambda r: bool((signin.get(r["id"]) or {}).get("signed_out"))  # noqa: E731
    return [{"id": r["id"], "title": r.get("title") or r["id"], "agent": r["agent"],
             "available": program_path(r) is not None, "verified": bool(r.get("verified")),
             "signed_out": out(r), "signin_at": (signin.get(r["id"]) or {}).get("at"),
             "signin_error": signin[r["id"]].get("error") if out(r) else None,
             "resume": _supports_resume(r),
             "modes": {k: m.get("about", "") for k, m in r["modes"].items()},
             "max_turns": r["max_turns"], "max_seconds": r["max_seconds"]} for r in cat["runners"].values()]


def _supports_resume(runner: Dict[str, Any]) -> bool:
    return any("{session_id}" in (a if isinstance(a, str) else " ".join(a)) for a in runner["argv"])


def expand_argv(templates: Iterable[Any], values: Dict[str, str]) -> List[str]:
    """Fill placeholders. A nested list is a group: dropped whole when one of its values is empty."""
    out: List[str] = []
    for arg in templates:
        group = arg if isinstance(arg, list) else [arg]
        names = {n for a in group for n in PLACEHOLDER.findall(a)}
        if isinstance(arg, list) and any(not values.get(n) for n in names):
            continue
        out += [PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), a) for a in group]
    return out


# ---- What the agent is asked to do ---------------------------------------------------------------

def resolve_item(companion: Path, kind: str, item: Optional[str], again: bool = False) -> Dict[str, Any]:
    """The item as the Studio shows it; refused when it does not exist in the project. ``again`` — a conversation
    about it goes on: that nothing is left to do is then no reason to refuse the owner's next words."""
    from .brief import build_brief, route_view
    from .registers import accepts_question_reply, registers_view
    from . import documents
    from .work import owner_tasks
    if kind not in ITEM_KINDS:
        raise ValueError("Неизвестный вид поручения")
    if kind in ("free", "duty"):
        return {"kind": kind, "id": None, "target": None, "title": "", "lines": []}
    if kind == "verify":
        from .route import said_stages
        view = route_view(companion)
        said = said_stages(view)
        if not said and not again:
            raise ValueError("Нет этапов, пройденных со слов владельца")
        titles = {s["id"]: s["title"] for s in view["stages"]}
        return {"kind": kind, "id": None, "target": None, "said": said,
                "title": "Сверить с файлами этапы, пройденные со слов владельца",
                "lines": [f"- {s} «{titles.get(s, s)}»" for s in said]}
    if kind == "place":
        from . import stage_work
        route = route_view(companion)
        if not route.get("stages"):
            raise ValueError("Маршрут не задан: сначала его задаёт владелец в мастере")
        work = stage_work.view(companion, route)
        if not stage_work.unplaced(work) and not again:
            raise ValueError("Все задачи уже разложены по этапам")
        lines = ["Этапы маршрута:"] + [f"- {s['id']} «{s['title']}»" for s in route["stages"]]
        lines += ["", *stage_work.laying(work)]
        return {"kind": kind, "id": None, "target": None, "title": "Разложить задачи по этапам пути", "lines": lines}
    if not isinstance(item, str) or not item or len(item) > 400 or any(ord(c) < 32 for c in item):
        raise ValueError("Не указано, что поручить")
    if kind == "task":
        brief = build_brief(companion)
        q = brief["queue"] or {}
        for i in q.get("items", []):
            if i["id"] == item:
                lines = [f"Где: {q.get('display_path', q.get('path'))}, строка {i['line']}"
                         + (f", раздел «{i['section']}»" if i.get("section") else "")]
                if i.get("raw_status"):
                    lines.append(f"Статус в файле: {i['raw_status']}")
                try:
                    whole = documents.item_block(companion, "task", item)["text"]
                except (ValueError, OSError):
                    whole = i.get("detail") or ""
                if whole:
                    lines.append(f"Задача целиком:\n{whole[:6000]}")
                return {"kind": kind, "id": item, "target": item, "title": i["title"], "lines": lines}
        for t in owner_tasks(ch.read_events(companion)):
            if t["id"] == item:
                return {"kind": kind, "id": item, "target": item, "title": t["text"],
                        "lines": ["Задачу добавил владелец в BuildBible (в файл задач проекта не пишется)."]}
        raise ValueError("Такой задачи нет в проекте")
    if kind == "question":
        for it in registers_view(companion)["questions"]["items"]:
            if it["id"] == item:
                if not accepts_question_reply(it) or it.get("record_kind") == "issue":
                    raise ValueError("Для этой записи нельзя поручить подготовку ответа.")
                lines = [f"Файл: {it.get('source')}" + (f", строка {it['line']}" if it.get("line") else "")]
                if it.get("text"):
                    lines.append(f"Текст: {it['text'][:3000]}")
                if it.get("answer"):
                    lines.append(f"Уже есть ответ владельца: {it['answer'].get('text', '')[:1000]}")
                return {"kind": kind, "id": item, "target": item, "title": it["title"], "lines": lines}
        raise ValueError("Такого вопроса нет в реестрах проекта")
    view = route_view(companion)
    for s in view.get("stages") or []:
        if s["id"] == item:
            labels = s.get("evidence_labels") or {}
            lines = [f"Направление: {s['track_id']}; код для инструментов: {s['id']} (цель {s['target']})"]
            if s.get("needs"):
                lines.append("Нужно: " + "; ".join(s["needs"]))
            if s.get("outputs"):
                out = s.get("output_labels") or {}
                lines.append("Получается: " + ", ".join(out.get(o, o) for o in s["outputs"]))
            if s.get("evidence_types"):
                lines.append("Виды доказательств: " + ", ".join(
                    f"{labels.get(k, k)} ({k})" for k in s["evidence_types"]))
            if s.get("blocked_by"):
                lines.append("Сначала владелец примет: " + ", ".join(s["blocked_by"]))
            lines.append(f"Статус: {s['status']}")
            return {"kind": kind, "id": item, "target": s["target"], "title": s["title"], "lines": lines}
    raise ValueError("Такого этапа нет на маршруте проекта")


def _duty_rules() -> List[str]:
    from .duty import FINISH_RULES
    return FINISH_RULES


STEPS = {
    "task": {
        "read": ("Разберись в задаче по файлам проекта: что уже есть, что нужно сделать, какие риски. "
                 "Ничего не меняй. Задачу не сдавай (report_result не вызывай): итог — план работы в последнем сообщении."),
        "edit": ("1) take_task('{id}'). 2) Сделай задачу в папке проекта. 3) Запусти проверки проекта через run_check "
                 "(только так они засчитываются). 4) Сдай через report_result('{id}', итог) по-русски: владелец решает по "
                 "этому ответу. То, что видно или слышно, дай парами «было → стало» в shows (снимок «было» сделай до правки), "
                 "отдельно скажи, что изменилось (changed), что проверено (checked) и что осталось (left). Если сделать нельзя — не сдавай, объясни в итоге."),
    },
    "stage": {
        "read": ("Сверь с файлами, что из нужного для этапа уже есть. Если этап по файлам выполнен — сдай его "
                 "через submit_stage('{id}', итог, evidence_type из видов доказательств этапа). Если нет — "
                 "не сдавай, перечисли в итоге, чего не хватает."),
        "edit": ("Доведи этап до результата в папке проекта, запусти проверки через run_check с task_id '{target}', "
                 "затем сдай через submit_stage('{id}', итог, evidence_type). Принимает только владелец."),
    },
    "verify": {
        "read": ("Вызови said_stages_to_verify. По каждому этапу из списка проверь файлы проекта и ответь "
                 "report_said_stage: confirmed (с файлами-доказательствами), missing или contradicts. "
                 "Ты только сообщаешь; принимает владелец."),
    },
    "place": {
        "read": ("Прочитай файл задач проекта и разложи открытые задачи по этапам через place_tasks. Раздел, где все задачи "
                 "об одном этапе, указывай целиком (sections, название раздела дословно из списка выше); раздел вперемешку "
                 "разбирай по задачам (tasks, код задачи — в списке; остальные порциями — place_tasks с offset). Файл задач не "
                 "меняй. Где этап не понятен, не угадывай: оставь без этапа и назови в итоге. Задачи и разделы, которые "
                 "разложил сам владелец, не меняются."),
    },
    "question": {
        "read": ("Предложи ответ на этот вопрос по материалам проекта. Отвечает владелец: сам ответ не записывай. "
                 "В итоге — предлагаемый ответ и на какие файлы он опирается."),
    },
    "free": {"read": "Выполни поручение владельца в рамках правил ниже."},
    # The agent on duty woke up by itself (onboarding/duty.py); how to end a run is part of the step.
    "duty": {
        "read": "Разбери события выше и сделай по ним, что можно, только читая проект. " + " ".join(_duty_rules()),
        "edit": ("Разбери события выше и сделай по ним работу. Задачу из очереди — как обычно: take_task, "
                 "run_check, report_result с парами «было → стало» в shows. " + " ".join(_duty_rules())),
    },
}


def build_prompt(companion: Path, item: Dict[str, Any], note: str, allow_edits: bool,
                 product: Path) -> str:
    from .brief import build_brief, render_compact
    mode = "edit" if allow_edits else "read"
    steps = STEPS[item["kind"]]
    step = steps.get(mode) or steps["read"]
    step = step.replace("{id}", str(item.get("id") or "")).replace("{target}", str(item.get("target") or ""))
    head = f"Поручение владельца ({ITEM_KINDS[item['kind']]})"
    lines = ["Ты работаешь над проектом по поручению владельца через BuildBible.", "",
             f"## {head}" + (f": {item['title']}" if item.get("title") else "")]
    if item.get("id"):
        lines.append(f"Код: {item['id']}")
    lines += item.get("lines", [])
    if note:
        lines += ["", "Примечание владельца:", note]
    lines += ["", "## Что сделать", step, "", "## Правила"]
    if item["kind"] in ("task", "stage") and item.get("target"):
        target_id = item["target"]
        lines.append(f"- Перед работой вызови agent_entry(task_id='{target_id}'), затем pending_changes "
                     f"и task_status(task_id='{target_id}'). Не меняй файлы при чужом claim, конфликте, отмене или приёмке. "
                     "Для редактирования или разрешённой сдачи получи take_task и сохрани возвращённый claim_id; при чисто read-only исследовании захват не нужен. Если это уже твоя передача, "
                     "проверь унаследованную точку resume_from. Передавай claim_id в run_check, report_result "
                     "и submit_stage; не подменяй старый ID новым после отказа без явного назначения. "
                     "Сохраняй task_checkpoint с точным следующим действием перед остановкой. "
                     "release_task освобождает только твою задачу; передачу другому исполнителю решает владелец.")

    if allow_edits:
        lines.append(f"- Владелец разрешил менять файлы в папке проекта ({product}) в рамках поручения. Вне её — ничего. "
                     "Не делай коммитов, не пушь, не меняй настройки git.")
    else:
        lines.append(f"- Только чтение: ничего не создавай, не меняй и не удаляй ни в папке проекта ({product}), ни вне её.")
    lines += [
        "- Начни с agent_entry: проверь область подключения, текущую задачу и следующие действия; project_brief и pending_changes уточняют состояние. "
        "Отчёты и сдача — через инструменты MCP-сервера buildbible (project_brief, report_result, submit_stage, "
        "report_said_stage, propose_wizard_question). «Готово» вычисляется из проверок, не из слов.",
        "- Вопрос владельцу — только через ask_owner: одно решение на вызов, не больше трёх. Дай варианты готовыми ответами, "
        "свой совет с причиной и что от ответа зависит: владелец отвечает одним нажатием. Если без ответа "
        "дальше нельзя — задай вопрос и закончи: владелец ответит, и работа продолжится с его ответом.",
        "- Сделал то, что владелец решил в ответе, — отметь это через report_answer_applied: что изменилось, где, чем проверено.",
        "- Работай итерациями: изучи, сделай, проверь себя. Опирайся на файлы, не придумывай.",
        "- Приватные источники не публикуй и никуда не отправляй.",
        "- Последнее сообщение — итог для владельца по-русски, до 15 строк: что сделано, что найдено, что осталось.",
        "", "## Сводка проекта из BuildBible", render_compact(build_brief(companion))]
    return "\n".join(lines)


def continuation_prompt(answer: str, question: Optional[str], allow_edits: bool) -> str:
    said = (f"На твой вопрос «{question}» владелец ответил: «{answer}»." if question
            else f"Владелец добавил: «{answer}».")
    rule = ("Файлы в папке проекта менять можно, без коммитов и пуша." if allow_edits
            else "Только чтение: ничего не меняй в папке проекта.")
    return (f"{said}\nПродолжи то же поручение по тем же правилам. {rule} Итог — через BuildBible; "
            "вопросы — через ask_owner. Последнее сообщение — итог по-русски: что сделано, что осталось.")


# ---- Reading what the client streams ---------------------------------------------------------------

def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _shown_path(value: Any, product: Optional[Path]) -> str:
    if not isinstance(value, str) or not value:
        return ""
    try:
        path = Path(value)
        if product and path.is_absolute():
            return path.resolve().relative_to(product.resolve()).as_posix() or "."
    except (OSError, ValueError):
        pass
    return value.replace("\\", "/")


def describe(tool: str, args: Any, words: Dict[str, str], product: Optional[Path]) -> str:
    """A tool call in plain words for the owner, from the data's ``tool_words``."""
    args = args if isinstance(args, dict) else {}
    template = words.get(tool)
    if template is None:
        if tool.startswith("bb:"):
            return f"вызывает BuildBible: {tool[3:]}"
        if tool.startswith("mcp:"):
            server, _, name = tool[4:].partition(":")
            return f"вызывает {server}: {name}"
        return f"использует {tool}"

    def fill(m: "re.Match[str]") -> str:
        key = m.group(1)
        value = args.get(key)
        if key in ("file_path", "path", "notebook_path"):
            shown = _shown_path(value, product)
            return "" if shown == "." else shown
        if key == "paths" and isinstance(value, list):
            return ", ".join(_shown_path(v, product) for v in value[:5]) + (" …" if len(value) > 5 else "")
        return _short(value, 120) if value not in (None, "") else ""
    return " ".join(PLACEHOLDER.sub(fill, template).split())


def _tool_name(name: str, runner: Dict[str, Any]) -> str:
    prefix = runner.get("mcp_tool_prefix") or ""
    if prefix and name.startswith(prefix):
        return "bb:" + name[len(prefix):]
    if name.startswith("mcp__"):
        parts = name.split("__", 2)
        return f"mcp:{parts[1]}:{parts[2] if len(parts) > 2 else ''}"
    return name


def _result_text(content: Any) -> str:
    if isinstance(content, list):
        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return content if isinstance(content, str) else ""


def parse_line(obj: Dict[str, Any], runner: Dict[str, Any], words: Dict[str, str],
               product: Optional[Path]) -> List[Dict[str, Any]]:
    """One line of the client's stream -> readable steps. Unknown lines yield nothing."""
    t = obj.get("type")
    steps: List[Dict[str, Any]] = []
    if runner["format"] == "stream_json":
        if t == "system" and obj.get("subtype") == "init":
            servers = {s.get("name"): s.get("status") for s in obj.get("mcp_servers") or [] if isinstance(s, dict)}
            bb = servers.get("buildbible")
            steps.append({"kind": "start", "text": f"Агент запущен: модель {obj.get('model') or '—'}; "
                          + ("BuildBible подключён" if bb == "connected" else f"BuildBible не подключён ({bb or 'нет'})"),
                          "ok": bb == "connected", "session_id": obj.get("session_id")})
        elif t == "assistant":
            for block in (obj.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text", "").strip():
                    steps.append({"kind": "say", "text": block["text"]})
                elif block.get("type") == "tool_use":
                    name = _tool_name(str(block.get("name", "")), runner)
                    steps.append({"kind": "tool", "id": block.get("id"), "tool": name,
                                  "text": describe(name, block.get("input"), words, product),
                                  "detail": _short(block.get("input"), 400)})
        elif t == "user":
            content = (obj.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    steps.append({"kind": "tool_result", "for": block.get("tool_use_id"),
                                  "ok": not block.get("is_error"), "text": _short(_result_text(block.get("content")), 600)})
        elif t == "result":
            sub = obj.get("subtype") or ""
            ok = sub == "success" and not obj.get("is_error")
            text = obj.get("result") if isinstance(obj.get("result"), str) else ""
            if not ok and not text:
                text = ("Достигнут предел шагов" if sub == "error_max_turns" else f"Ошибка клиента: {sub or 'неизвестно'}")
            steps.append({"kind": "result", "ok": ok, "text": text, "turns": obj.get("num_turns"),
                          "cost_usd": obj.get("total_cost_usd"), "duration_ms": obj.get("duration_ms"),
                          "session_id": obj.get("session_id"),
                          "denied": len(obj.get("permission_denials") or [])})
    else:  # exec_jsonl: thread / turn / item events
        item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
        kind = item.get("type") or item.get("item_type")
        if t == "thread.started":
            steps.append({"kind": "start", "text": "Агент запущен", "ok": True, "session_id": obj.get("thread_id")})
        elif t == "item.started" and kind == "command_execution":
            steps.append({"kind": "tool", "id": item.get("id"), "tool": "command_execution",
                          "text": describe("command_execution", item, words, product), "detail": _short(item.get("command"), 400)})
        elif t == "item.started" and kind == "mcp_tool_call":
            server, name = item.get("server", ""), item.get("tool", "")
            tool = f"bb:{name}" if server == runner.get("mcp_tool_server") else f"mcp:{server}:{name}"
            steps.append({"kind": "tool", "id": item.get("id"), "tool": tool,
                          "text": describe(tool, item.get("arguments"), words, product), "detail": _short(item.get("arguments"), 400)})
        elif t == "item.completed" and kind == "agent_message" and (item.get("text") or "").strip():
            steps.append({"kind": "say", "text": item["text"]})
        elif t == "item.completed" and kind in ("command_execution", "mcp_tool_call"):
            ok = item.get("exit_code") == 0 if kind == "command_execution" else item.get("status") != "failed"
            steps.append({"kind": "tool_result", "for": item.get("id"), "ok": ok,
                          "text": _short(item.get("aggregated_output") or item.get("result") or item.get("error") or "", 600)})
        elif t == "item.completed" and kind == "file_change":
            paths = [c.get("path") for c in item.get("changes") or [] if isinstance(c, dict)]
            steps.append({"kind": "tool", "id": item.get("id"), "tool": "file_change",
                          "text": describe("file_change", {"paths": paths}, words, product), "detail": ""})
        elif t == "item.completed" and kind == "error":
            steps.append({"kind": "note", "text": _short(item.get("message"), 600), "ok": False})
        elif t == "turn.completed":
            steps.append({"kind": "result", "ok": True, "text": "", "usage": obj.get("usage")})
        elif t in ("turn.failed", "error"):
            err = obj.get("error") if isinstance(obj.get("error"), dict) else {}
            steps.append({"kind": "result", "ok": False, "text": _short(err.get("message") or obj.get("message") or "Ошибка", 600)})
    return steps


# ---- Runs: start, stream, stop ----------------------------------------------------------------------

_LOCK = threading.Lock()
_ACTIVE: Dict[str, "_Run"] = {}  # run id -> live run


def _runs_dir(companion: Path) -> Path:
    return Path(companion) / "runs"


def _run_dir(companion: Path, run_id: str) -> Path:
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise ValueError("Некорректный номер запуска")
    return _runs_dir(companion) / run_id


def _secrets(env: Dict[str, str]) -> List[str]:
    return sorted({v for k, v in env.items() if SECRET_NAME.search(k) and isinstance(v, str) and len(v) >= 8},
                  key=len, reverse=True)


class _Run:
    def __init__(self, companion: Path, run_id: str, summary: Dict[str, Any], runner: Dict[str, Any],
                 words: Dict[str, str], tree: Tree, secrets: List[str], prompt: str):
        self.companion, self.id, self.summary, self.runner, self.words = companion, run_id, summary, runner, words
        self.tree, self.secrets, self.prompt = tree, secrets, prompt
        self.dir = _run_dir(companion, run_id)
        self.product = Path(summary["product"])
        self.stop_reason: Optional[str] = None
        self.done = threading.Event()
        self.last_save = 0.0
        self.bytes = 0
        self.last_say = ""
        self.result: Optional[Dict[str, Any]] = None
        self.timer = threading.Timer(runner["max_seconds"], self.stop, kwargs={"reason": "timeout"})
        self.timer.daemon = True

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            if secret in text:
                text = text.replace(secret, "[скрыто]")
        return text

    def save(self) -> None:
        ch._write_json(self.dir / "run.json", self.summary)
        self.last_save = time.monotonic()

    def start(self) -> None:
        threading.Thread(target=self._feed, daemon=True).start()
        threading.Thread(target=self._errors, daemon=True).start()
        threading.Thread(target=self._pump, daemon=True).start()
        self.timer.start()

    def _feed(self) -> None:
        try:
            self.tree.proc.stdin.write(self.prompt.encode("utf-8"))
            self.tree.proc.stdin.close()
        except OSError:
            pass

    def _errors(self) -> None:
        written = 0
        with (self.dir / "stderr.log").open("ab") as log:
            for raw in iter(self.tree.proc.stderr.readline, b""):
                if written < STDERR_LIMIT:
                    data = self.redact(raw.decode("utf-8", "replace")).encode("utf-8")
                    log.write(data)
                    log.flush()
                    written += len(data)

    def _pump(self) -> None:
        try:
            with (self.dir / "events.jsonl").open("ab") as out:
                for raw in iter(self.tree.proc.stdout.readline, b""):
                    line = self.redact(raw.decode("utf-8", "replace")).strip()
                    if not line:
                        continue
                    if self.bytes < EVENTS_LIMIT:
                        data = (line + "\n").encode("utf-8")
                        out.write(data)
                        out.flush()
                        self.bytes += len(data)
                    else:
                        self.summary["truncated"] = True
                    self._digest(line)
            rc = self.tree.proc.wait()
        except Exception as exc:  # the run must end with a status, whatever the stream was
            self.summary["error"] = f"Ошибка чтения вывода: {exc}"
            self.tree.kill()
            rc = self.tree.proc.poll()
        finally:
            self.timer.cancel()
        self._finish(rc)

    def _digest(self, line: str) -> None:
        try:
            obj = json.loads(line)
        except ValueError:
            return
        if not isinstance(obj, dict):
            return
        s = self.summary
        for step in parse_line(obj, self.runner, self.words, self.product):
            s["steps"] = s.get("steps", 0) + 1
            sid = step.get("session_id")
            if isinstance(sid, str) and SESSION_ID.match(sid):
                s["session_id"] = sid
            if step["kind"] == "tool":
                s["tools"] = s.get("tools", 0) + 1
                s["doing"] = step["text"]
            elif step["kind"] == "say":
                self.last_say = step["text"]
                s["doing"] = _short(step["text"], 140)
            elif step["kind"] == "start":
                s["connected"] = step.get("ok")
            elif step["kind"] == "result":
                self.result = step
                for key in ("turns", "cost_usd", "duration_ms", "denied"):
                    if step.get(key) is not None:
                        s[key] = step[key]
        if obj.get("type") == "system" and obj.get("subtype") == "init" and isinstance(obj.get("model"), str):
            s["model"] = obj["model"][:80]
        used = context_usage(obj, self.runner, s.get("model"))
        if used:
            s["context"] = {**(s.get("context") or {}), **used}
        if obj.get("type") in ("result", "system") or time.monotonic() - self.last_save > 1.5:
            self.save()

    def stop(self, reason: str = "owner") -> bool:
        if self.done.is_set():
            return True
        self.stop_reason = self.stop_reason or reason
        return self.tree.kill()

    def _finish(self, rc: Optional[int]) -> None:
        """Final status. The journal gets its record first: whoever sees «finished» also finds the event."""
        from .work import code_state
        s = self.summary
        result = self.result or {}
        text = (result.get("text") or self.last_say or "").strip()
        final: Dict[str, Any] = {"exit_code": rc, "result": text[:20000],
                                 "seconds": round(time.time() - s["started_ts"], 1)}
        if self.stop_reason == "owner":
            final["status"] = "cancelled"
        elif self.stop_reason == "shutdown":
            final.update(status="interrupted", error="Студия остановлена во время работы")
        elif self.stop_reason == "timeout":
            final.update(status="failed", error=f"Превышено время: {self.runner['max_seconds']} с")
        elif result.get("ok") and rc == 0:
            final["status"] = "finished"
        else:
            tail = ""
            try:
                tail = (self.dir / "stderr.log").read_text(encoding="utf-8", errors="replace").strip()[-400:]
            except OSError:
                pass
            final.update(status="failed", error=s.get("error") or (
                result.get("text") if result and not result.get("ok") else None)
                or f"Программа завершилась с кодом {rc}" + (f": {tail}" if tail else ""))
        final["product_changed"] = code_state(self.product) != s.get("product_state")
        final["status_text"] = STATUS_TEXT[final["status"]]
        status, agent = final["status"], s["agent"]
        kind = {"finished": "agent_run_finished", "cancelled": "agent_run_cancelled"}.get(status, "agent_run_failed")
        by = "owner" if status == "cancelled" else f"agent:{agent}"
        words = {"finished": f"Агент {agent} закончил поручение",
                 "cancelled": f"Владелец остановил агента {agent}"}.get(status, f"Поручение агенту {agent} не выполнено")
        detail = text if status == "finished" else (final.get("error") or "")
        if final["product_changed"] and not s["allow_edits"]:
            detail += " Внимание: файлы проекта изменились во время запуска только для чтения."
        try:
            ch._record(self.companion, by, kind, s.get("target"), f"{words}: {_short(detail, 600)}" if detail else words,
                       run=self.id, runner=s["runner"])
        except (OSError, TimeoutError, ValueError):
            pass
        s.pop("doing", None)
        s.update(final, finished_at=_now())
        _note_signin(s["runner"], status, final.get("error"))
        self.tree.close()
        # A handoff that ended well starts the new conversation now, while this run is still the live one: run.json
        # is written for the last time below, before the run leaves _ACTIVE (see load_summary), and the next
        # conversation is already under way when the project looks free.
        if s.get("handoff_plan") and status == "finished":
            _continue_from_handoff(self.companion, s, text)
        self.save()
        with _LOCK:
            _ACTIVE.pop(self.id, None)
        self.done.set()


def _active_for(companion: Path) -> Optional["_Run"]:
    """The run that works for the project now. One that has its final status is only saving it."""
    key = str(Path(companion).resolve())
    return next((r for r in _ACTIVE.values() if str(r.companion.resolve()) == key
                 and r.summary.get("status") == "running"), None)


def start_run(companion: Path, runner_id: str, kind: str, item: Optional[str], note: str = "",
              allow_edits: bool = False, *, resume_of: Optional[str] = None, prompt: Optional[str] = None,
              session_id: Optional[str] = None, question: Optional[str] = None,
              title: Optional[str] = None, handoff: Optional[Dict[str, Any]] = None,
              handoff_from: Optional[str] = None) -> Dict[str, Any]:
    """Owner only (the HTTP adapter authenticates). Nothing of the request reaches argv but data ids."""
    from .agent_setup import cli_argv
    from .route import request_verify_said
    from .work import code_state
    companion = Path(companion).resolve()
    note = (note or "").strip()
    if len(note) > NOTE_LIMIT:
        raise ValueError(f"Примечание длиннее {NOTE_LIMIT} символов")
    if kind in ("free", "duty") and not note and not prompt:
        raise ValueError("Напишите, что поручить агенту")
    cat = load_catalog()
    runner = cat["runners"].get(runner_id)
    if runner is None:
        raise ValueError("Такого агента нет в каталоге")
    program = program_path(runner)
    if not program:
        raise ValueError(f"Программа агента «{runner.get('title') or runner_id}» не найдена на этом компьютере")
    if session_id is not None and not SESSION_ID.match(session_id):
        raise ValueError("Некорректный номер разговора")
    product = ch.source_path(companion, "product")
    if not product.is_dir():
        raise ValueError("Папка проекта не найдена: проект переехал?")
    target = resolve_item(companion, kind, item, again=bool(resume_of or handoff_from))
    mode = runner["modes"]["edit" if allow_edits else "read"]
    from .jobs import input_lock
    with input_lock(companion), _LOCK:
        # The owner may ask for read-only inspection of another actor's task.
        # An editing run, however, cannot be used to silently bypass a durable claim.
        if allow_edits and kind in ("task", "stage") and target.get("target"):
            from .claims import claim_state
            errors: List[int] = []
            journal = ch.read_events(companion, errors)
            if errors:
                raise ValueError("Task journal is damaged; reconcile before starting an editing run.")
            claim = claim_state(journal, target["target"])
            if claim["status"] in ("cancelled", "accepted", "awaiting_review", "conflict"):
                raise ValueError(f"Task is {claim['status']}; reload its state before assigning an editing run.")
            if claim["holder"] not in (None, f"agent:{runner['agent']}"):
                raise ValueError(f"Task is already held by {claim['holder']}; explicit owner handoff is required.")
        if _active_for(companion):
            raise RunBusy("У этого проекта уже работает агент: дождитесь конца или остановите его")
        if kind == "verify":  # the request is the owner's journal record, the same as the button «Попросить агента сверить»
            from .brief import route_view
            states = {s["id"]: (s.get("verify") or {}).get("state") for s in route_view(companion)["stages"]}
            unasked = [s for s in target["said"] if states.get(s) != "requested"]
            if unasked:
                request_verify_said(companion, "owner", unasked)
        run_id = "r-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        run_dir = _run_dir(companion, run_id)
        tmp = run_dir / "tmp"
        tmp.mkdir(parents=True)
        cli = cli_argv(sys.executable)
        mcp_args = cli[1:] + ["mcp", str(companion), "--agent", runner["agent"]]
        mcp_env = {"BUILDBIBLE_RUN_ID": run_id}
        mcp_file = run_dir / "mcp.json"
        if runner["mcp_config"] == "json_file":
            ch._write_json(mcp_file, {"mcpServers": {"buildbible": {"type": "stdio", "command": cli[0],
                                                                    "args": mcp_args, "env": mcp_env}}})
        values = {
            "mcp_config": str(mcp_file), "permission_mode": mode.get("permission_mode", ""),
            "builtin_tools": ",".join(mode.get("builtin_tools", [])), "allowed_tools": ",".join(mode.get("allowed", [])),
            "denied_tools": ",".join(mode.get("denied", [])), "max_turns": str(runner["max_turns"]),
            "model": runner.get("model") or "", "session_id": session_id or "", "sandbox": mode.get("sandbox", ""),
            "mcp_command_json": json.dumps(cli[0]), "mcp_args_json": json.dumps(mcp_args),
            "mcp_env_toml": "{" + ", ".join(f"{k}={json.dumps(v)}" for k, v in mcp_env.items()) + "}",
        }
        argv = [program] + expand_argv(runner["argv"], values)
        if program.lower().endswith((".cmd", ".bat")) and not all(CMD_SAFE.match(a) for a in argv[1:]):
            raise ValueError("Аргументы для этой программы содержат небезопасные для cmd.exe символы")
        text = prompt or build_prompt(companion, target, note, allow_edits, product)
        env = {k: v for k, v in os.environ.items() if k not in set(runner.get("env_unset") or [])}
        env.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), BUILDBIBLE_RUN_ID=run_id)
        summary = {
            "id": run_id, "runner": runner_id, "runner_title": runner.get("title") or runner_id,
            "agent": runner["agent"], "kind": kind, "item": target.get("id"), "target": target.get("target"),
            "title": title or target.get("title") or _short(note, 120), "note": note, "allow_edits": bool(allow_edits),
            "status": "running", "status_text": STATUS_TEXT["running"], "started_at": _now(),
            "started_ts": time.time(), "product": str(product), "resume_of": resume_of, "question": question,
            "session_id": session_id, "max_turns": runner["max_turns"], "max_seconds": runner["max_seconds"],
            "product_state": code_state(product), "product_dirty": _dirty_files(product), "steps": 0, "tools": 0,
            "read_marks": True,  # runs from before the read marks (V-111) count as read
            **({"handoff_plan": handoff} if handoff else {}), **({"handoff_from": handoff_from} if handoff_from else {}),
            # What was started, without the brief: data ids and the run's own files, never the environment.
            "argv": [Path(argv[0]).name] + argv[1:],
        }
        ch._write_json(run_dir / "run.json", summary)
        (run_dir / "prompt.txt").write_text(text, encoding="utf-8")
        what = summary["title"] or ITEM_KINDS[kind]
        ch._record(companion, "owner", "agent_run_started", target.get("target"),
                   f"Поручено агенту {runner['agent']} ({ITEM_KINDS[kind]}): {_short(what, 200)}"
                   + (" — можно менять файлы проекта" if allow_edits else " — только чтение")
                   + (f". Примечание: {_short(note, 300)}" if note and kind != "free" else ""),
                   run=run_id, runner=runner_id, allow_edits=bool(allow_edits))
        try:
            tree = Tree(argv, str(product), env)
        except OSError as exc:
            summary.update(status="failed", status_text=STATUS_TEXT["failed"], error=f"Программа не запустилась: {exc}",
                           finished_at=_now())
            ch._write_json(run_dir / "run.json", summary)
            ch._record(companion, f"agent:{runner['agent']}", "agent_run_failed", target.get("target"),
                       f"Поручение агенту {runner['agent']} не выполнено: программа не запустилась", run=run_id,
                       runner=runner_id)
            return public(summary)
        run = _Run(companion, run_id, summary, runner, cat["tool_words"], tree, _secrets(env), text)
        _ACTIVE[run_id] = run
    run.start()
    return public(summary)


def public(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in summary.items() if k not in ("started_ts", "product_state", "product_dirty")}


def load_summary(companion: Path, run_id: str) -> Dict[str, Any]:
    path = _run_dir(companion, run_id) / "run.json"
    if not path.is_file():
        raise FileNotFoundError("Такого запуска нет")
    # A live run is read from memory: its thread rewrites run.json, and on Windows reading the file while it is
    # being replaced fails with PermissionError. The run writes the file for the last time before it leaves
    # _ACTIVE, so a run that is not live has a settled file.
    live = _ACTIVE.get(run_id)
    if live is not None:
        return live.summary
    summary = json.loads(path.read_text(encoding="utf-8"))
    if summary.get("status") == "running":  # nobody owns it: the Studio stopped while it ran
        summary.update(status="interrupted", status_text=STATUS_TEXT["interrupted"], finished_at=_now(),
                       error="Студия была остановлена во время работы агента")
        ch._write_json(path, summary)
    return summary


def list_runs(companion: Path, limit: int = 50) -> List[Dict[str, Any]]:
    root = _runs_dir(companion)
    if not root.is_dir():
        return []
    ids = sorted((p.name for p in root.iterdir() if RUN_ID.match(p.name)), reverse=True)[:limit]
    out = []
    for run_id in ids:
        try:
            summary = load_summary(companion, run_id)
            out.append({**public(summary), "unread": is_unread(companion, summary)})
        except (OSError, ValueError):
            continue
    return out


def conversation(companion: Path, run_id: str, after: int = 0) -> Dict[str, Any]:
    """The run's summary and its readable steps from line ``after`` of the stored stream."""
    companion = Path(companion).resolve()
    summary = load_summary(companion, run_id)
    try:
        cat = load_catalog()
        runner, words = cat["runners"].get(summary["runner"]), cat["tool_words"]
    except (OSError, ValueError):
        runner, words = None, {}
    path = _run_dir(companion, run_id) / "events.jsonl"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    steps: List[Dict[str, Any]] = []
    after = max(0, int(after))
    product = Path(summary.get("product") or ".")
    for number, line in enumerate(lines[after:], start=after):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and runner:
            for step in parse_line(obj, runner, words, product):
                step.pop("session_id", None)
                steps.append({**step, "line": number})
    out = {"run": {**public(summary), "quiet": is_quiet(companion, run_id),
                   "context": context_view(companion, summary), "handoff": handoff_view(companion, summary, runner)},
           "steps": steps, "next": len(lines)}
    if summary.get("status") != "running" or after == 0:
        out["outcomes"] = outcomes(companion, summary)
        out["questions"] = questions.of_run(companion, run_id)
    return out


# ---- Read and unread conversations (V-111) -------------------------------------------------------------
# The owner's own mark, kept beside the run (not in the journal: it is how far he read, not a change of the work).
# A conversation is unread when it ended and its stream grew since he last looked; «Ждут меня» lists recent ones.

SEEN_FILE = "seen.json"
UNREAD_DAYS = 7


def _stream_size(companion: Path, run_id: str) -> int:
    try:
        return (_run_dir(companion, run_id) / "events.jsonl").stat().st_size
    except OSError:
        return 0


def is_unread(companion: Path, summary: Dict[str, Any]) -> bool:
    if summary.get("status") == "running" or not summary.get("id"):
        return False
    try:
        seen = json.loads((_run_dir(companion, summary["id"]) / SEEN_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return bool(summary.get("read_marks"))  # a run from before the read marks counts as read
    except (OSError, ValueError):
        return True
    if not isinstance(seen, dict) or seen.get("unread"):
        return True  # marked unread by the owner
    try:
        return _stream_size(companion, summary["id"]) > int(seen["size"])
    except (KeyError, TypeError, ValueError):
        return True


def mark_seen(companion: Path, run_id: str, seen: bool = True) -> Dict[str, Any]:
    """The owner read the conversation (or wants it marked unread again). Nothing else changes."""
    companion = Path(companion).resolve()
    summary = load_summary(companion, run_id)
    path = _run_dir(companion, run_id) / SEEN_FILE
    ch._write_json(path, {"size": _stream_size(companion, run_id), "at": _now()} if seen else {"unread": True, "at": _now()})
    return {"id": run_id, "unread": is_unread(companion, summary)}


# The owner may turn the phone notifications off for one conversation (V-111, part 1): it still waits in «Ждут меня»,
# only no notification is sent about it (onboarding/push.py). Kept beside the run, like the read mark.
QUIET_FILE = "quiet.json"


def is_quiet(companion: Path, run_id: Any) -> bool:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        return False  # a run named in an agent's event is only trusted when it looks like one
    return (_run_dir(Path(companion), run_id) / QUIET_FILE).is_file()


def set_quiet(companion: Path, run_id: str, quiet: bool) -> Dict[str, Any]:
    companion = Path(companion).resolve()
    load_summary(companion, run_id)
    path = _run_dir(companion, run_id) / QUIET_FILE
    if quiet:
        ch._write_json(path, {"quiet": True, "at": _now()})
    else:
        path.unlink(missing_ok=True)
    return {"id": run_id, "quiet": quiet}


def unread_runs(companion: Path, days: int = UNREAD_DAYS) -> List[Dict[str, Any]]:
    """Conversations that ended in the last ``days`` days and that the owner has not read since."""
    now = datetime.now(timezone.utc)
    root = _runs_dir(companion)
    if not root.is_dir():
        return []
    # A run id starts with its start time: runs started long before the window are not even opened.
    since = (now.timestamp() - (days + 1) * 86400)
    recent = []
    for p in root.iterdir():
        if RUN_ID.match(p.name):
            try:
                started = datetime.strptime(p.name[2:17], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if started.timestamp() >= since:
                recent.append(p.name)
    out = []
    for run_id in sorted(recent, reverse=True):
        try:
            summary = load_summary(companion, run_id)
        except (OSError, ValueError):
            continue
        if not is_unread(companion, summary):
            continue
        run = public(summary)
        try:
            ended = datetime.fromisoformat(str(run.get("finished_at")))
        except ValueError:
            continue
        if (now - ended).total_seconds() > days * 86400:
            continue
        said = run.get("result") if run.get("status") == "finished" else (run.get("error") or run.get("result"))
        first = next((line.strip() for line in str(said or "").splitlines() if line.strip()), "")
        out.append({**run, "text": _short(first or run.get("status_text") or "", 300)})
    return out


# ---- Files the agent read and changed (V-111) ---------------------------------------------------------
# Read-only: the list comes from the run's own stream, the state and the differences from git in the product folder.

DIFF_LIMIT = 200 * 1024


def _touched(lines: List[str], runner: Dict[str, Any], tool_files: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``[{"tool", "use", "path"}]`` for every file call in the stream that was not refused, in order."""
    out: List[Dict[str, Any]] = []
    failed: set = set()

    def add(tool: str, args: Any, call: Any = None) -> None:
        spec = tool_files.get(tool)
        if spec is None or not isinstance(args, dict):
            return
        for key in spec["args"]:
            value = args.get(key)
            for path in value if isinstance(value, list) else [value]:
                if isinstance(path, str) and path.strip():
                    out.append({"tool": tool, "use": spec["use"], "path": path.strip(), "call": call})

    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if runner["format"] == "stream_json" and obj.get("type") in ("assistant", "user"):
            for block in (obj.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    add(_tool_name(str(block.get("name", "")), runner), block.get("input"), block.get("id"))
                elif block.get("type") == "tool_result" and block.get("is_error"):
                    failed.add(block.get("tool_use_id"))  # refused or failed: the file was not read or changed
        elif runner["format"] == "exec_jsonl" and obj.get("type") == "item.completed":
            item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
            if (item.get("type") or item.get("item_type")) == "file_change" and item.get("status") != "failed":
                add("file_change", {"paths": [c.get("path") for c in item.get("changes") or [] if isinstance(c, dict)]})
    return [{k: v for k, v in t.items() if k != "call"} for t in out if t["call"] is None or t["call"] not in failed]


DIRTY_LIMIT = 300


def _dirty_files(product: Path, limit: int = DIRTY_LIMIT) -> List[str]:
    """Paths of the product already changed (or new) when a run starts: their differences are not only the agent's.

    A new folder stays one entry ending in ``/``. Past ``limit`` entries the list ends with ``"*"``: anything
    may have been changed before.
    """
    from .work import _git
    names = [name for _, name in _status_entries(_git(Path(product), "status", "--porcelain=v1", "-z"))]
    return names[:limit] + ["*"] if len(names) > limit else names


def _under(path: str, entries: Dict[str, Any]) -> Optional[Any]:
    """The value for ``path`` or for a folder entry (``dir/``) that holds it."""
    if path in entries:
        return entries[path]
    parts = path.split("/")
    for n in range(len(parts) - 1, 0, -1):
        folder = "/".join(parts[:n]) + "/"
        if folder in entries:
            return entries[folder]
    return None


def _status_entries(raw: Optional[bytes]):
    """``(code, path)`` from ``git status --porcelain=v1 -z``: one code per file, a rename's old name skipped."""
    entries = iter((raw or b"").decode("utf-8", "replace").split("\0"))
    for entry in entries:
        if len(entry) < 4:
            continue
        xy = entry[:2]
        if xy[0] in "RC":
            next(entries, None)  # a rename or copy carries its old name as the next entry
        code = "??" if xy == "??" else "!!" if xy == "!!" else "U" if "U" in xy or xy in ("AA", "DD") else \
            (xy[1] if xy[1] != " " else xy[0])
        yield code, entry[3:]


def _inside(product: Path, path: str) -> Optional[str]:
    """The path relative to the product folder, or None when it points outside it."""
    try:
        full = (product / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
        rel = full.relative_to(product.resolve()).as_posix()
    except (OSError, ValueError):
        return None
    return rel if rel not in ("", ".") else None


def _run_context(companion: Path, run_id: str):
    companion = Path(companion).resolve()
    path = _run_dir(companion, run_id) / "run.json"
    if not path.is_file():
        raise FileNotFoundError("Такого запуска нет")
    live = _ACTIVE.get(run_id)  # a live run is read from memory, as in load_summary: its thread rewrites the file
    summary = live.summary if live is not None else json.loads(path.read_text(encoding="utf-8"))
    cat = load_catalog()
    runner = cat["runners"].get(summary.get("runner"))
    if runner is None:
        raise ValueError("Агента этого запуска больше нет в каталоге")
    events = _run_dir(companion, run_id) / "events.jsonl"
    lines = events.read_text(encoding="utf-8", errors="replace").splitlines() if events.is_file() else []
    product = Path(summary.get("product") or ".")
    start = (summary.get("product_state") or {}).get("head")
    if not (isinstance(start, str) and re.fullmatch(r"[0-9a-f]{7,64}", start)):
        start = None  # only a commit id goes to git
    return summary, product, start, _touched(lines, runner, cat["tool_files"])


def run_files(companion: Path, run_id: str) -> Dict[str, Any]:
    """Which files the agent read and changed in this run, with their git state now. Nothing is written."""
    from .work import _git

    summary, product, start, touched = _run_context(companion, run_id)
    files: Dict[str, Dict[str, Any]] = {}
    for t in touched:
        rel = _inside(product, t["path"])
        key = rel or t["path"].replace("\\", "/")
        row = files.setdefault(key, {"path": key, "inside": rel is not None, "read": 0, "changed": 0})
        row[t["use"]] += 1
    fold = (lambda p: p.lower()) if sys.platform == "win32" else (lambda p: p)  # Windows names ignore case
    status: Dict[str, str] = {}
    git = start is not None and (product / ".git").exists()
    inside = [r["path"] for r in files.values() if r["inside"] and r["changed"]]
    if git and inside:
        raw = _git(product, "--literal-pathspecs", "status", "--porcelain=v1", "-z", "--ignored=matching",
                   "--untracked-files=all", "--", *inside)
        for code, name in _status_entries(raw):
            status[fold(name)] = code
        committed = _git(product, "--literal-pathspecs", "diff", "--name-only", "-z", f"{start}..HEAD", "--", *inside) or b""
        for name in committed.decode("utf-8", "replace").split("\0"):
            if name and fold(name) not in status:
                status[fold(name)] = "committed"  # changed in a commit made since the run started
    dirty = summary.get("product_dirty")
    before = {fold(p): True for p in dirty} if isinstance(dirty, list) else None
    rows = sorted(files.values(), key=lambda r: (not r["changed"], not r["inside"], r["path"]))
    for r in rows:
        own = r["changed"] and r["inside"]
        r["state"] = _under(fold(r["path"]), status) if own else None
        # None: not known (a run started before this was recorded); True also when too much was changed to list.
        r["changed_before"] = (bool(_under(fold(r["path"]), before) or "*" in before) if before is not None else None) \
            if own else None
    return {"run": run_id, "git": git, "start": start, "running": summary.get("status") == "running",
            "changed": [r for r in rows if r["changed"]], "read": [r for r in rows if r["read"] and not r["changed"]]}


def run_file_diff(companion: Path, run_id: str, path: str) -> Dict[str, Any]:
    """How a file the agent changed differs now from the commit the run started on (later commits included)."""
    from .work import _git

    summary, product, start, touched = _run_context(companion, run_id)
    rel = _inside(product, path)
    if rel is None or not any(t["use"] == "changed" and _inside(product, t["path"]) == rel for t in touched):
        raise ValueError("Этот файл агент в этом запуске не менял")
    if start is None or not (product / ".git").exists():
        raise ValueError("Папка проекта не под git: различия показать не из чего")
    tracked = (_git(product, "--literal-pathspecs", "ls-files", "--error-unmatch", "--", rel) is not None
               or _git(product, "cat-file", "-e", f"{start}:{rel}") is not None)  # was there when the run started
    if tracked:
        diff = _git(product, "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "--no-color", start, "--", rel)
        if diff is None:
            raise ValueError("git не смог показать различия")
        text = diff.decode("utf-8", "replace")
    else:
        target = product / rel
        if not target.is_file():
            return {"path": rel, "diff": "", "cut": False, "note": "Файла сейчас нет: агент его создал и потом убрал, или он вне git."}
        with target.open("rb") as f:
            data = f.read(DIFF_LIMIT + 1)
        if b"\0" in data[:8000]:
            return {"path": rel, "diff": "", "cut": False, "binary": True,
                    "note": "Новый двоичный файл, ещё не в git: различия текстом не показать."}
        text = "".join(f"+{line}\n" for line in data.decode("utf-8", "replace").splitlines())
        text = f"новый файл, ещё не в git\n{text}"
    cut = len(text) > DIFF_LIMIT
    return {"path": rel, "diff": text[:DIFF_LIMIT], "cut": cut,
            "note": "Различия с состоянием на начало запуска, вместе с коммитами после него и правками других людей."}


def outcomes(companion: Path, summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the agent recorded in BuildBible during this run (results, stage reports, questions)."""
    names = {**ch.AGENT_KINDS, **ch.ROUTE_KINDS, **ch.RUN_KINDS}
    agent = f"agent:{summary.get('agent')}"
    start = summary.get("started_at") or ""
    end = summary.get("finished_at")
    rows = []
    for e in ch.read_events(companion):
        if e.get("by") != agent or e["at"] < start or (end and e["at"] > end) or e["kind"].startswith("agent_run_"):
            continue
        rows.append({"id": e["id"], "kind": e["kind"], "label": names.get(e["kind"], e["kind"]),
                     "target": e.get("target"), "text": _short(e.get("text", ""), 300), "at": e["at"]})
    return rows


def cancel(companion: Path, run_id: str) -> Dict[str, Any]:
    _run_dir(companion, run_id)
    run = _ACTIVE.get(run_id)
    if run is None or str(run.companion) != str(Path(companion).resolve()):
        summary = load_summary(Path(companion).resolve(), run_id)
        return {"stopped": summary.get("status") != "running", "run": public(summary)}
    stopped = run.stop("owner")
    if not stopped:
        raise RuntimeError(f"Не удалось остановить процесс {run.tree.pid}: он ещё работает")
    run.done.wait(10)
    return {"stopped": True, "run": public(run.summary)}


def active_runs() -> List[Dict[str, Any]]:
    """Agent runs working right now in this Studio (all of them are started here, by the owner)."""
    with _LOCK:
        runs = list(_ACTIVE.values())
    return [{"id": r.id, "companion": str(r.companion), "agent": r.summary.get("agent"),
             "runner_title": r.summary.get("runner_title"), "title": r.summary.get("title") or "",
             "started_at": r.summary.get("started_at"), "doing": r.summary.get("doing")} for r in runs if not r.done.is_set()]


def stop_all(reason: str = "shutdown") -> List[Dict[str, Any]]:
    """Stop every agent run of this Studio: on shutdown, or by the owner (``reason="owner"``, the run
    is then recorded as cancelled by him). Returns each run with ``stopped`` true/false."""
    out = []
    for run in list(_ACTIVE.values()):
        try:
            stopped = run.stop(reason)
            stopped = run.done.wait(5) and stopped
        except Exception:
            stopped = False
        out.append({"id": run.id, "companion": str(run.companion), "agent": run.summary.get("agent"),
                    "stopped": bool(stopped)})
    return out


atexit.register(stop_all)


def follow_up(companion: Path, run_id: str, text: str, allow_edits: Optional[bool] = None,
              question: Optional[str] = None) -> Dict[str, Any]:
    """Continue a finished run with the owner's words: the same conversation when the client can resume."""
    companion = Path(companion).resolve()
    base = load_summary(companion, run_id)
    if base.get("status") == "running":
        raise RunBusy("Агент ещё работает над этим поручением")
    text = (text or "").strip()
    if not text or len(text) > NOTE_LIMIT:
        raise ValueError(f"Нужен текст от 1 до {NOTE_LIMIT} символов")
    edits = base.get("allow_edits", False) if allow_edits is None else bool(allow_edits)
    runner = load_catalog()["runners"].get(base["runner"])
    if runner is None:
        raise ValueError("Агента этого запуска больше нет в каталоге")
    session = base.get("session_id") if _supports_resume(runner) else None
    if session:
        prompt = continuation_prompt(text, question, edits)
    else:
        target = _target_of(companion, base)
        earlier = (base.get("result") or "")[:3000]
        prompt = (build_prompt(companion, target, base.get("note", ""), edits, Path(base["product"]))
                  + f"\n\n## Предыдущий запуск\nИтог агента: {earlier or '—'}\n\n" + continuation_prompt(text, question, edits))
    # The owner's new words are this run's note; the item and its title stay those of the first run.
    return start_run(companion, base["runner"], base["kind"], base.get("item"), text, edits,
                     resume_of=run_id, prompt=prompt, session_id=session, question=question, title=base.get("title"))


def _target_of(companion: Path, base: Dict[str, Any]) -> Dict[str, Any]:
    """What a run worked on, again, for a prompt that starts a conversation anew."""
    if base["kind"] == "free":
        return {"kind": "free", "id": None, "target": None, "title": base.get("title", ""), "lines": []}
    return resolve_item(companion, base["kind"], base.get("item"), again=True)


# ---- How full the conversation is, and the handoff (V-111, part 2) -----------------------------------------
# The client says with every answer how much of its context the conversation takes and, at the end, how big the
# window is. From HANDOFF_AT percent on the Studio offers «Подвести итог и продолжить»: the agent writes a handoff in
# the same conversation (read-only), and a new conversation of the same work starts from it. «Позже» hides the offer
# for a day, «Не для этого разговора» for good; both are kept per conversation in runs/handoff.json.

HANDOFF_AT = 70  # percent of the window
HANDOFF_FILE = "handoff.json"
HANDOFF_LATER = 86400  # seconds
HANDOFF_LIMIT = 12000  # characters of the handoff the new conversation gets
HANDOFF_NOTE = "Подвести итог и продолжить в новом разговоре"
HANDOFF_PROMPT = (
    "Владелец просит подвести итог. Разговор заполнился, и работа продолжится в новом разговоре, который начнётся "
    "только с твоей передачи дел: всего остального новый агент знать не будет.\n"
    "Ничего не меняй в файлах и не отчитывайся в BuildBible. Последним сообщением напиши передачу дел по-русски, "
    "до 60 строк, только факты из этого разговора:\n"
    "- поручение и его цель;\n- что сделано: файлы, решения;\n- что проверено и чем;\n"
    "- ответы и решения владельца, договорённости;\n- что осталось и какой следующий шаг;\n- где что лежит.")
_USAGE_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")


def _count(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0


def context_usage(obj: Dict[str, Any], runner: Dict[str, Any], model: Optional[str] = None) -> Dict[str, int]:
    """How much of the context one line of the stream reports: ``used`` from an answer of the main conversation,
    ``window`` from the end of the run. A client that does not report it gives nothing."""
    if runner.get("format") != "stream_json":
        return {}
    t = obj.get("type")
    if t == "assistant" and not obj.get("parent_tool_use_id"):  # an answer inside a helper agent is its own context
        usage = (obj.get("message") or {}).get("usage")
        used = sum(_count(usage.get(k)) for k in _USAGE_KEYS) if isinstance(usage, dict) else 0
        return {"used": used} if used else {}
    if t == "result" and isinstance(obj.get("modelUsage"), dict):
        models = {k: v for k, v in obj["modelUsage"].items() if isinstance(v, dict) and _count(v.get("contextWindow"))}
        if not models:
            return {}
        main = models.get(model) if model else None
        if main is None:  # the model that carried the conversation read the most
            main = max(models.values(), key=lambda v: _count(v.get("inputTokens")) + _count(v.get("cacheReadInputTokens")))
        return {"window": _count(main["contextWindow"])}
    return {}


def context_view(companion: Path, summary: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """{used, window, percent} of the conversation, or None when the client said nothing. A run that is still going
    takes the window from the earlier runs of the same conversation."""
    ctx = summary.get("context") or {}
    used, window = _count(ctx.get("used")), _count(ctx.get("window"))
    if not used:
        return None
    earlier, seen = summary, 0
    while not window and earlier.get("resume_of") and seen < 5:
        try:
            earlier = load_summary(companion, earlier["resume_of"])
        except (OSError, ValueError):
            break
        if earlier.get("session_id") != summary.get("session_id"):
            break
        window, seen = _count((earlier.get("context") or {}).get("window")), seen + 1
    return {"used": used, "window": window or None,
            "percent": min(100, round(used * 100 / window)) if window else None}


def _handoff_marks(companion: Path) -> Dict[str, Any]:
    try:
        marks = json.loads((_runs_dir(companion) / HANDOFF_FILE).read_text(encoding="utf-8"))
        return marks if isinstance(marks, dict) else {}
    except (OSError, ValueError):
        return {}


def handoff_view(companion: Path, summary: Dict[str, Any], runner: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What the conversation view offers: ``can`` give the work over to a new conversation, ``suggest`` it now."""
    view: Dict[str, Any] = {"at": HANDOFF_AT}
    for key in ("handoff_from", "handoff_next", "handed_off", "handoff_error"):
        if summary.get(key):
            view[key.replace("handoff_", "")] = summary[key]
    if summary.get("handoff_plan"):
        view["is_handoff"] = True
        view["then"] = summary["handoff_plan"].get("then") or ""
        if (summary.get("status") == "finished" and not summary.get("handoff_next") and not summary.get("handoff_error")
                and summary.get("id") not in _ACTIVE):
            view["error"] = "Новый разговор не начался: Студия остановилась раньше. Подведите итог ещё раз."
    # The work moved on when a handoff asked here, or one asked again from it, started the new conversation;
    # while one of them runs, nothing new is offered here.
    moved, busy, link = bool(summary.get("handoff_next")), False, summary
    for _ in range(5):
        if moved or not link.get("handed_off"):
            break
        try:
            link = load_summary(companion, link["handed_off"])
        except (OSError, ValueError):
            break
        moved, busy = bool(link.get("handoff_next")), busy or link.get("status") == "running"
    if busy:
        view["busy"] = True
    session = summary.get("session_id")
    ctx = context_view(companion, summary) or {}
    # Something to sum up: the run ended well, or the agent did talk before it failed (not a run refused at sign-in).
    talked = summary.get("status") == "finished" or bool(ctx.get("used"))
    view["can"] = bool(summary.get("status") != "running" and session and runner and _supports_resume(runner)
                       and not moved and not busy and talked)
    mark = _handoff_marks(companion).get(session or "") or {}
    later = mark.get("later_ts") if isinstance(mark.get("later_ts"), (int, float)) else 0
    view["suggest"] = bool(view["can"] and (ctx.get("percent") or 0) >= HANDOFF_AT and not mark.get("never")
                           and time.time() >= later)
    return view


def handoff_later(companion: Path, run_id: str, never: bool = False) -> Dict[str, Any]:
    """The owner put the offer off for a day, or turned it off for this conversation."""
    companion = Path(companion).resolve()
    session = load_summary(companion, run_id).get("session_id")
    if not session:
        raise ValueError("У этого запуска нет разговора, который можно продолжить")
    with _LOCK:
        marks = _handoff_marks(companion)
        marks[session] = {"never": True, "at": _now()} if never else {"later_ts": time.time() + HANDOFF_LATER, "at": _now()}
        ch._write_json(_runs_dir(companion) / HANDOFF_FILE, marks)
    return {"id": run_id, "never": never}


def start_handoff(companion: Path, run_id: str, text: str = "", allow_edits: Optional[bool] = None) -> Dict[str, Any]:
    """Owner: the agent writes a handoff in this conversation; when it is done a new conversation of the same work
    starts from it, with the owner's ``text`` if he wrote one. Returns the handoff run."""
    companion = Path(companion).resolve()
    base = load_summary(companion, run_id)
    if base.get("status") == "running":
        raise RunBusy("Агент ещё работает над этим поручением")
    text = (text or "").strip()
    if len(text) > NOTE_LIMIT:
        raise ValueError(f"Текст длиннее {NOTE_LIMIT} символов")
    runner = load_catalog()["runners"].get(base["runner"])
    if runner is None:
        raise ValueError("Агента этого запуска больше нет в каталоге")
    view = handoff_view(companion, base, runner)
    if view.get("busy"):
        raise RunBusy("Итог этого разговора уже подводится: новый разговор начнётся, когда агент допишет передачу дел")
    if not view["can"]:
        raise ValueError("Итог этого разговора уже подведён: продолжение идёт в новом разговоре" if base.get("handed_off")
                         or base.get("handoff_next") else
                         "Этот агент не продолжает разговоры: подводить итог некому. Дайте новое поручение.")
    # A failed handoff is tried again from the conversation it was asked in, with the owner's words of then.
    first = base.get("handoff_plan") or {}
    work = load_summary(companion, first["of"]) if first.get("of") else base
    edits = (first.get("allow_edits", work.get("allow_edits", False)) if allow_edits is None else bool(allow_edits))
    plan = {"of": work["id"], "then": text or first.get("then", ""), "allow_edits": bool(edits)}
    run = start_run(companion, base["runner"], base["kind"], base.get("item"), HANDOFF_NOTE, False, resume_of=run_id,
                    prompt=HANDOFF_PROMPT, session_id=base["session_id"], title=work.get("title"), handoff=plan)
    if run.get("status") == "running":
        base["handed_off"] = run["id"]
        ch._write_json(_run_dir(companion, run_id) / "run.json", base)
    return run


def _continue_from_handoff(companion: Path, summary: Dict[str, Any], handoff: str) -> None:
    """The handoff run ended well: start the new conversation of the same work from what it wrote. Marks the
    handoff's ``summary`` with the new run or the error; the run saves it."""
    plan = summary["handoff_plan"]
    try:
        if not handoff.strip():
            raise ValueError("агент не написал передачу дел")
        work = load_summary(companion, plan["of"])
        handoff = handoff.strip()
        if len(handoff) > HANDOFF_LIMIT:  # what is left and the next step come last: keep the end too
            half = HANDOFF_LIMIT // 2
            handoff = handoff[:half] + "\n\n[…середина передачи сокращена…]\n\n" + handoff[-half:]
        edits, then = bool(plan.get("allow_edits")), (plan.get("then") or "").strip()
        rule = ("Файлы в папке проекта менять можно, без коммитов и пуша." if edits
                else "Только чтение: ничего не меняй в папке проекта.")
        prompt = (build_prompt(companion, _target_of(companion, work), work.get("note", ""), edits, Path(work["product"]))
                  + "\n\n## Передача дел из прошлого разговора\n"
                  "Это новый разговор о той же работе. Прошлый разговор заполнился, и агент в нём оставил передачу дел. "
                  "Опирайся на неё и на файлы, сделанное заново не делай.\n\n" + handoff + "\n\n"
                  + (continuation_prompt(then, None, edits) if then else
                     f"Продолжи работу с того места, где остановился прошлый разговор. {rule} Итог — через BuildBible; "
                     "вопросы — через ask_owner. Последнее сообщение — итог по-русски: что сделано, что осталось."))
        new = start_run(companion, work["runner"], work["kind"], work.get("item"), then, edits, resume_of=summary["id"],
                        prompt=prompt, title=work.get("title"), handoff_from=summary["id"])
        if new.get("status") != "running":
            raise RuntimeError(new.get("error") or "программа агента не запустилась")
        summary["handoff_next"] = new["id"]
        mark_seen(companion, summary["id"])  # a step on the way: the new conversation is what the owner reads
    except Exception as exc:  # the handoff stays readable; the owner can start again from it
        summary["handoff_error"] = f"Новый разговор не начался: {exc}"
