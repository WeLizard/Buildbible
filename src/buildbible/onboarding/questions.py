"""Everything a project asks its owner, as one stream (V-156, docs/plan/QUESTIONS.md).

Three places ask: the project's own register (``registers.py``, a file that is only read), agents (``ask_owner``)
and BuildBible itself about the connection (``owner_questions`` of the mapping). Here they get one shape, so the
Studio shows them the same way: the question, why it is asked, the ways to choose from with an advice, what waits
for the answer, the answer and what became of it.

* The owner's decision is one journal event; the project's file is not touched. ``choice`` is the text of an offered
  way: when the file offers something else by now, the answer is refused, not guessed.
* Taking a decision back is an event too (``question_reopened`` names it in ``ref``). Readers skip what was taken back.
* An agent carries an answer out and says so (``report_applied``). It never answers for the owner.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

from . import changes as ch
from . import registers, viewer_files

ASKED, ANSWERED = "agent_question", "agent_question_answer"
SETUP = re.compile(r"^owner-question-(\d{1,3})$")
DROPPED = "Неактуально"
QUESTION_LIMIT, ANSWER_LIMIT, WHY_LIMIT, OPTION_LIMIT = 4000, 20000, 1200, 400
HEADLINE = 180         # a longer question is shown by its first sentence, the whole of it under «Полный текст»
MAX_OPEN = 10          # questions one agent may keep waiting
OPTIONS = (2, 6)
HOWS = ("answer", "later", "drop")


# ---- What agents ask -----------------------------------------------------------------------------------

def _picture(companion: Path, value: Any) -> Dict[str, str]:
    """``path`` of the project or ``companion:path``: an agent shows only a picture that is there."""
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError("Картинка — путь к файлу проекта или «companion:путь» к файлу BuildBible")
    root, path = ("companion", value[10:]) if value.startswith("companion:") else ("product", value.removeprefix("product:"))
    base = companion if root == "companion" else ch.source_path(companion, root)
    found = viewer_files.resolve(base, path.strip(), "file")
    if viewer_files.kind_of(found.name) != "image":
        raise ValueError(f"Это не картинка: {path}")
    return {"root": root, "path": PurePosixPath(*viewer_files.clean_relative(path)).as_posix()}


def _line(value: Any, what: str, limit: int) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{what} — строка до {limit} символов")
    return value.strip()


def _ways(companion: Path, options: Any, recommended: Any) -> Dict[str, Any]:
    if options is None:
        if recommended is not None:
            raise ValueError("Совет указывает на вариант: приложите варианты")
        return {}
    if not isinstance(options, list) or not OPTIONS[0] <= len(options) <= OPTIONS[1]:
        raise ValueError(f"Вариантов — от {OPTIONS[0]} до {OPTIONS[1]}")
    ways = []
    for one in options:
        text = _line(one.get("text") if isinstance(one, dict) else one, "Вариант", OPTION_LIMIT)
        if not text or text in [w["text"] for w in ways]:
            raise ValueError("Варианты не должны быть пустыми и повторяться")
        picture = one.get("image") if isinstance(one, dict) else None
        ways.append({"text": text, **({"image": _picture(companion, picture)} if picture else {})})
    out: Dict[str, Any] = {"options": ways}
    if recommended is not None:
        if isinstance(recommended, bool) or not isinstance(recommended, int) or not 1 <= recommended <= len(ways):
            raise ValueError("recommended — номер варианта, считая с 1")
        out["recommended"] = recommended - 1
    return out


def ask_owner(companion: Path, agent: str, question: str, about: Optional[str] = None, run_id: Optional[str] = None, *,
              options: Any = None, recommended: Any = None, because: Any = None, why: Any = None, details: Any = None,
              topic: Any = None, images: Any = None, blocks: Any = None) -> Dict[str, Any]:
    """An agent asks the owner. Nothing is decided: the owner answers in the Studio («Ждут меня», «Вопросы»)."""
    from . import runs  # lazy: the runs show the questions asked in them
    companion = Path(companion)
    ch._check_name("agent", agent)
    if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_LIMIT:
        raise ValueError(f"Вопрос — от 1 до {QUESTION_LIMIT} символов")
    if about is not None and (not isinstance(about, str) or len(about) > 400 or any(ord(c) < 32 for c in about)):
        raise ValueError("about — код задачи, вопроса или этапа (до 400 символов)")
    if images is not None and (not isinstance(images, list) or len(images) > 12):
        raise ValueError("Картинок — не больше 12")
    ask = {**_ways(companion, options, recommended), "recommendation": _line(because, "Причина совета", WHY_LIMIT),
           "why": _line(why, "Почему спрашиваешь", WHY_LIMIT), "details": _line(details, "Полный текст", ANSWER_LIMIT),
           "topic": _line(topic, "Тема", 60), "blocks": _line(blocks, "Что стоит без ответа", WHY_LIMIT),
           "images": [_picture(companion, i) for i in images or []]}
    ask = {k: v for k, v in ask.items() if v not in (None, [])}
    run = run_id if isinstance(run_id, str) and runs.RUN_ID.match(run_id) else None
    if about is None and run:
        try:
            about = runs.load_summary(companion, run).get("target")
        except (OSError, ValueError):
            about = None

    def check(events: List[Dict[str, Any]]) -> None:
        mine = [q for q in agent_questions(events) if q["agent"] == agent and not q["answer"]]
        if len(mine) >= MAX_OPEN:
            raise ValueError(f"У агента уже {MAX_OPEN} вопросов без ответа: дождитесь ответов владельца")
    return ch.record_checked(companion, f"agent:{agent}", ASKED, about or None, question.strip(), check, run=run, ask=ask or None)


def agent_questions(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Questions agents asked, with the owner's answer that is in force (journal order)."""
    out: Dict[str, Dict[str, Any]] = {}
    void = ch.taken_back(events)
    for e in events:
        if e["kind"] == ASKED and str(e.get("by", "")).startswith("agent:"):
            out[e["id"]] = {"id": e["id"], "agent": e["by"][len("agent:"):], "text": e["text"], "at": e["at"],
                            "about": e.get("target"), "run": e.get("run"), "ask": e.get("ask") or {}, "answer": None}
        elif e["kind"] == ANSWERED and e.get("by") == "owner" and e.get("ref") in out and e["id"] not in void:
            out[e["ref"]]["answer"] = registers.answer_of(e)
    return list(out.values())


def for_the_agent(events: List[Dict[str, Any]], question: Dict[str, Any]) -> tuple:
    """What a run goes on with: (the question, the answer), or (None, all of them) when it asked several things; and the
    ids of these answers."""
    asked = [q for q in agent_questions(events) if q["run"] == question["run"] and q["answer"]]
    ids = [q["answer"]["id"] for q in asked]
    if len(asked) < 2:
        return question["text"], question["answer"]["text"], ids
    return None, "Ответы на твои вопросы.\n" + "\n".join(f"{n}. {_headline(q['text'])}\n→ {q['answer']['text']}" for n, q in enumerate(asked, 1)), ids


def _go_on(companion: Path, decided: List[str]) -> List[Dict[str, Any]]:
    """Conversations that stopped at these questions and have an answer to go on with: how many of their questions are
    still open, and the question whose answer was given last."""
    from . import runs  # lazy, as above
    events = ch.read_events(companion)
    asked, later, out = agent_questions(events), registers.put_off(events), []
    for run in dict.fromkeys(q["run"] for q in asked if q["id"] in decided and q["run"]):
        try:
            if runs.load_summary(companion, run).get("status") == "running":
                continue  # it still works and reads the answer by itself
        except (OSError, ValueError):
            continue
        mine = [q for q in asked if q["run"] == run]
        answered = [q for q in mine if q["answer"]]
        if answered:
            out.append({"run": run, "question": max(answered, key=lambda q: q["answer"]["at"])["id"],
                        "left": sum(1 for q in mine if not q["answer"] and q["id"] not in later)})
    return out


def answer_agent(companion: Path, question_id: str, text: str, pick: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not isinstance(text, str) or not text.strip() or len(text) > ANSWER_LIMIT:
        raise ValueError("Ответ пустой или слишком длинный")
    asked = next((q for q in agent_questions(ch.read_events(companion)) if q["id"] == question_id), None)
    if asked is None:
        raise ValueError("Такого вопроса агента нет")

    def check(events: List[Dict[str, Any]]) -> None:
        if next(q for q in agent_questions(events) if q["id"] == question_id)["answer"]:
            raise ValueError("На этот вопрос вы уже ответили")
    event = ch.record_checked(companion, "owner", ANSWERED, asked["about"], text, check, ref=question_id, run=asked["run"], pick=pick)
    return {"question": asked, "answer": event}


# ---- One shape for all ---------------------------------------------------------------------------------

def _headline(text: str) -> str:
    """The question itself out of a long text: up to its question mark, or the first sentence; a note in brackets is skipped."""
    first = (re.sub(r"^\[[^\]\n]*\]\s*", "", text.strip()) or text.strip()).split("\n", 1)[0].strip()
    if len(first) <= HEADLINE:
        return first
    end = re.search(r"\?(?=\s)", first[:HEADLINE]) or re.search(r"[.!…](?=\s)", first[:HEADLINE])
    return first[:end.end()] if end else first[:HEADLINE - 1].rstrip() + "…"


def _from_agent(companion: Path, q: Dict[str, Any]) -> Dict[str, Any]:
    from . import runs  # lazy, as above
    ask, title = q["ask"], _headline(q["text"])
    whole = "\n\n".join(t for t in (q["text"] if title != q["text"] else "", ask.get("details", "")) if t)
    item = {**{k: v for k, v in ask.items() if k != "details"}, "id": q["id"], "from": "agent", "title": title, "text": whole,
            "author": q["agent"], "date": q["at"], "about": q["about"], "run": q["run"], "answer": q["answer"]}
    if q["run"] and not q["answer"]:
        try:
            run = runs.load_summary(companion, q["run"])
        except (OSError, ValueError):
            return item
        # A run that ended with a question goes on only with the answer; a live one still works.
        item["run_waits"] = run.get("status") != "running"
        if item["run_waits"] and not item.get("blocks") and run.get("title"):
            item["blocks"] = f"поручение «{run['title']}»"
    return item


def _setup(companion: Path, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """BuildBible's own questions about how to read the project; a control of the owner answers some of them."""
    from .checks import approved  # lazy: checks read the project
    asked = ch._read_json(companion / "onboarding" / "mapping.json", {}).get("owner_questions") or []
    if not asked:
        return []
    void, answers = ch.taken_back(events), {}
    for e in events:
        if e["kind"] == "answer" and e["id"] not in void:
            answers[e.get("target")] = registers.answer_of(e)
    checks_chosen, out = bool(approved(companion)), []
    for n, q in enumerate(asked, start=1):
        target, text = f"owner-question-{n}", str(q.get("question") or "")
        answer = answers.get(target)
        if answer:  # the event holds the question too, for the agent that reads it alone
            answer = {**answer, "text": answer["text"].removeprefix(text).lstrip("\n→ ")}
        elif (q.get("topic") == "pipeline" and checks_chosen) or q.get("decided"):
            continue  # decided by the owner's own control: approved checks, a chosen task list
        title = _headline(text)
        out.append({"id": target, "from": "setup", "title": title, "text": text if title != text else "", "topic": "setup",
                    "asks": q.get("topic"), "why": "BuildBible спрашивает, как читать этот проект.", "answer": answer})
    return out


def _carried(companion: Path, item: Dict[str, Any], applied: Dict[str, Dict[str, Any]], acks: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
    """What became of the answer: an agent said it is done, has read it, or nobody has taken it yet."""
    answer = item.get("answer") or {}
    if answer.get("id"):
        done = applied.get(answer["id"])
        if done:
            return {"state": "applied", **done}
        said = {agent: marks.get(answer["id"]) for agent, marks in acks.items()}
        for state, word in (("applied", "applied"), ("read", "acknowledged")):
            by = next((a for a, s in said.items() if s == word), None)
            if by:
                return {"state": state, "by": by}
    said = item.get("applied")  # the project's file says so itself, unless it speaks of an answer before this one
    if said and (not answer.get("id") or _not_before(said["at"], answer["at"])):
        return {"state": "applied", **said}
    return {"state": "waiting"}


def _not_before(said: str, answered: str) -> bool:
    """A day alone is compared as a day; without a date it is not known, so no."""
    if len(said) < 11:
        return bool(said) and said >= answered[:len(said)]
    try:
        first, second = (datetime.fromisoformat(t.replace("Z", "+00:00")) for t in (said, answered))
        return (first if first.tzinfo else first.replace(tzinfo=timezone.utc)) >= second
    except ValueError:
        return False


def _ready(companion: Path, items: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """State, topic and the fate of the answer; what stops the work first, then by topics, the order kept inside."""
    later, topics = registers.put_off(events), registers.topic_titles()
    applied = {e["ref"]: {"by": e["by"].removeprefix("agent:"), "at": e["at"], "text": e["text"],
                          **{k: e[k] for k in ("files", "checked") if e.get(k)}}
               for e in events if e["kind"] == "question_applied" and e.get("ref")}
    acks = ({p.stem: ch._read_json(p, {}) for p in sorted((companion / "events" / "acks").glob("*.json"))}
            if any(i.get("answer") for i in items) else {})
    names = list(topics)
    for item in items:
        if "bucket" not in item:
            if item["id"] in later:
                item["later"] = later[item["id"]]
            item["bucket"] = ("closed" if registers.dropped(item["answer"]) else "answered" if item["answer"]
                              else "later" if item.get("later") else "open")
        if item.get("answer"):
            item["carried"] = _carried(companion, item, applied, acks)
        item.pop("applied", None)
        topic = item.get("topic") or ("agents" if item["from"] == "agent" else "")
        item["topic"] = topic
        item["topic_title"] = topics.get(topic) or {"agents": "Спрашивают агенты", "": "Остальное"}.get(topic, topic)

    def place(item: Dict[str, Any]) -> tuple:
        topic = item["topic"]
        return (not item.get("blocks"), names.index(topic) if topic in names else len(names) + (topic == ""))
    return sorted(items, key=place)


def waiting(companion: Path, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Questions of agents and of BuildBible without an answer: «Ждут меня». The project's own are counted there apart."""
    companion = Path(companion)
    found = [*(_from_agent(companion, q) for q in agent_questions(events) if not q["answer"]),
             *(q for q in _setup(companion, events) if not q["answer"])]
    return [i for i in _ready(companion, found, events) if i["bucket"] == "open"]


def of_run(companion: Path, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Questions of agents, newest last; with ``run_id`` only those of that conversation."""
    companion, events = Path(companion), ch.read_events(companion)
    found = [_from_agent(companion, q) for q in agent_questions(events) if run_id is None or q["run"] == run_id]
    order = {i["id"]: n for n, i in enumerate(found)}
    return sorted(_ready(companion, found, events), key=lambda i: order[i["id"]])


def view(companion: Path, own: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The whole stream of the project. ``own``: its register, when it has been read already."""
    companion = Path(companion)
    events = ch.read_events(companion)
    own = own or registers.registers_view(companion)["questions"]
    items = [*({**i, "from": "project"} for i in own["items"]), *(_from_agent(companion, q) for q in agent_questions(events)),
             *_setup(companion, events)]
    return {**own, "items": _ready(companion, items, events)}


# ---- The owner decides ---------------------------------------------------------------------------------

def _words(item: Dict[str, Any], decision: Dict[str, Any]) -> tuple:
    """The text of the answer for the one who reads it alone, and what was picked."""
    how, choice, own = decision.get("how", "answer"), decision.get("choice"), (decision.get("text") or "").strip()
    if how == "drop":
        return f"{DROPPED}: {own}" if own else DROPPED, {"how": "drop"}
    if choice is None:
        return own, None
    ways = [o["text"] for o in item.get("options") or []]
    if choice not in ways:
        raise ValueError("Варианты этого вопроса изменились. Откройте его ещё раз.")
    return f"{choice}\n{own}" if own else choice, {"how": "option", "option": ways.index(choice), "choice": choice, **({"note": own} if own else {})}


def _in_force(events: List[Dict[str, Any]], question: str) -> Dict[str, List[str]]:
    """The owner's decisions on this question that he has not taken back: ids of the answers and of the «not now»."""
    void, found = ch.taken_back(events), {"answer": [], "later": []}
    for e in events:
        if e.get("by") != "owner" or e["id"] in void:
            continue
        if e["kind"] == ANSWERED and e.get("ref") == question or e.get("target") == question and (
                e["kind"] == registers.ANSWER_KIND or e["kind"] == "answer" and SETUP.match(question)):
            found["answer"].append(e["id"])
        elif e["kind"] == "question_later" and e.get("target") == question:
            found["later"].append(e["id"])
    return found


def _decide(companion: Path, item: Dict[str, Any], decision: Dict[str, Any]) -> str:
    def once(what: str, said: str):
        # Another window may have decided since this one was drawn: seen under the journal's lock.
        def check(events: List[Dict[str, Any]]) -> None:
            if _in_force(events, item["id"])[what]:
                raise ValueError(said)
        return check
    if decision.get("how", "answer") not in HOWS:
        raise ValueError(f"how — одно из: {', '.join(HOWS)}")
    if decision.get("how") == "later":
        if item["bucket"] != "open":
            raise ValueError("Отложить можно только открытый вопрос")
        return ch.record_checked(companion, "owner", "question_later", item["id"], (decision.get("text") or ""),
                                 once("later", "Этот вопрос вы уже отложили"))["id"]
    if item["from"] == "project" and not registers.accepts_question_reply(item):
        raise ValueError("Эта запись доступна только для чтения.")
    text, pick = _words(item, decision)
    if not text or len(text) > ANSWER_LIMIT:
        raise ValueError("Ответ пустой или слишком длинный")
    if item["from"] == "agent":
        return answer_agent(companion, item["id"], text, pick)["answer"]["id"]
    if item["from"] == "setup":
        text = f"{item['text'] or item['title']}\n→ {text}"
    kind = "answer" if item["from"] == "setup" else registers.ANSWER_KIND
    return ch.record_checked(companion, "owner", kind, item["id"], text, once("answer", "На этот вопрос вы уже ответили"), pick=pick)["id"]


FROM_PHONE = "С привязанного телефона можно решать только вопросы самого проекта. Этот решите в Студии на компьютере."


def _of_project(question: Optional[str]) -> bool:
    return bool(question) and not str(question).startswith("e-") and not SETUP.match(str(question))


def decide(companion: Path, decisions: List[Dict[str, Any]], project_only: bool = False) -> Dict[str, Any]:
    """The owner's answers, one or a whole topic at once: each is saved by itself, a refused one does not stop the rest.
    ``runs``: the agents' conversations these answers let go on. ``project_only``: a paired phone, whose rights end there."""
    companion = Path(companion)
    items = {i["id"]: i for i in view(companion)["items"]}
    done, failed = [], []
    for decision in decisions:
        item = items.get(decision.get("id"))
        try:
            if item is None:
                raise ValueError("Такого вопроса в проекте уже нет")
            if project_only and not _of_project(item["id"]):
                raise ValueError(FROM_PHONE)
            done.append({"id": item["id"], "event": _decide(companion, item, decision)})
        except ValueError as exc:
            failed.append({"id": decision.get("id"), "error": str(exc)})
    return {"done": _with_items(companion, done), "failed": _with_items(companion, failed),
            "runs": _go_on(companion, [d["id"] for d in done])}


def take_back(companion: Path, event_ids: List[str], project_only: bool = False) -> Dict[str, Any]:
    """The owner takes his decisions back: the questions are open again. Agents are told so, and an answer that waits in
    the queue of a busy agent leaves it. A decision taken back before is not an error: the question is open, as asked."""
    from . import duty  # lazy: the agent on duty reads the runs
    companion, done, failed = Path(companion), [], []
    events = {e["id"]: e for e in ch.read_events(companion)}
    for event_id in dict.fromkeys(event_ids):
        e = events.get(event_id) or {}
        question = e.get("ref") if e.get("kind") == ANSWERED else e.get("target")
        if e.get("by") != "owner" or not question or not (e["kind"] in (ANSWERED, registers.ANSWER_KIND, "question_later")
                                                          or e["kind"] == "answer" and SETUP.match(question)):
            failed.append({"id": question, "event": event_id, "error": "Такого ответа нет"})
            continue
        if project_only and not _of_project(question):
            failed.append({"id": question, "event": event_id, "error": FROM_PHONE})
            continue
        # Older journals may hold several answers to one question: all of them go, so that it is open again.
        void = _in_force(ch.read_events(companion), question)["later" if e["kind"] == "question_later" else "answer"]
        for one in void:
            ch.record_checked(companion, "owner", "question_reopened", question, "", lambda events: None, ref=one)
        duty.drop_answers(companion, void)
        done.append({"id": question, "event": event_id})
    return {"done": _with_items(companion, done), "failed": _with_items(companion, failed)}


def _with_items(companion: Path, done: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not done:
        return []
    now = {i["id"]: i for i in view(companion)["items"]}
    return [{**d, "item": now.get(d["id"])} for d in done]


# ---- An agent carries the answers out ------------------------------------------------------------------

def to_carry_out(companion: Path) -> List[Dict[str, Any]]:
    """Answers given in BuildBible that no agent has said to be done, oldest first."""
    found = [i for i in view(companion)["items"] if (i.get("answer") or {}).get("id") and i["carried"]["state"] != "applied"]
    return sorted(found, key=lambda i: i["answer"]["at"])


def render_to_carry_out(companion: Path) -> str:
    found = to_carry_out(companion)
    if not found:
        return "Ответов, которые никто не выполнил, нет."
    lines = [f"Ответы владельца, которые ещё никто не выполнил: {len(found)}. Сделал — report_answer_applied(question_id, what)."]
    for i in found[-40:]:
        about = f" · к {i['about']}" if i.get("about") else ""
        read = f" · прочитал {i['carried']['by']}" if i["carried"].get("by") else ""
        lines += ["", f"{i['id']} ({i['answer']['at'][:10]}{about}{read})", f"  Вопрос: {i['title']}",
                  "  Ответ: " + i["answer"]["text"].strip().replace("\n", "\n         ")]
    return "\n".join(lines)


def report_applied(companion: Path, agent: str, question_id: str, what: str, files: Any = None, checked: Any = None) -> Dict[str, Any]:
    """An agent did what the owner answered: what changed, in which files, how it was checked."""
    companion = Path(companion)
    ch._check_name("agent", agent)
    text, checked = _line(what, "Что сделано", 2000), _line(checked, "Чем проверено", 600)
    if not text:
        raise ValueError("Напиши, что сделано по этому ответу")
    if files is not None and (not isinstance(files, list) or len(files) > 20 or not all(isinstance(f, str) and 0 < len(f) <= 400 for f in files)):
        raise ValueError("files — до 20 путей файлов")
    item = next((i for i in view(companion)["items"] if i["id"] == question_id), None)
    if item is None:
        raise ValueError(f"Вопроса «{question_id}» в проекте нет")
    answer = (item.get("answer") or {}).get("id")
    if not answer:
        raise ValueError("Владелец ещё не ответил на этот вопрос в BuildBible")

    def check(events: List[Dict[str, Any]]) -> None:
        if answer in ch.taken_back(events):
            raise ValueError("Владелец забрал этот ответ назад: вопрос снова открыт")
    done = ch.record_checked(companion, f"agent:{agent}", "question_applied", question_id, text, check, ref=answer, files=files or None, checked=checked)
    ch.ack(companion, agent, [answer], "applied")  # said once: the answer does not come to this agent again
    return done
