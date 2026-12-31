"""«Досье»: everything known about a character, a prop or another thing of the project on one page (V-170, step 8).

The owner's words (24.12.2026): a dossier is a system by templates — the same page for every character, another set of fields for a
prop, and it lives in BuildBible for any project, while what is written in it belongs to the project. So nothing is stored here:

* the fields are the card (``onboarding/cards.py``, ``catalog/cards.json`` and the project's own fields);
* the stages are the steps of the conveyor (``onboarding/conveyor.py``);
* what is there and what is missing is counted from the files (``dossier/kit.py``, ``catalog/kits.json``);
* what the owner says of a picture of an artist's sheet is his mark on that file, the one «Просмотр и оценка» keeps;
* where the things of a character sit on its body is in the companion (``dossier/fitting.py``, ``catalog/fitting.json``);
* how a character is built from a picture to a file for the engine is a board of its own (``dossier/build.py``, V-143).

The page is ``dossier/ui``; changes of a field, a new thing and hand-ins go through the same addresses as the rest of the Studio.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ...onboarding import card_fields, cards, conveyor, jobs
from ..dossier import build, fitting, kit
from . import review_board, review_guide
from .folders import GUIDES, project_folders

TOOL = "dossier"
UI_DIR = Path(__file__).resolve().parents[1] / "dossier" / "ui"
AT_ONCE = 60       # cards of a shelf in one answer
LATEST = 3         # the takes of a part an agent is told of
SAID_MAX = 2000    # letters of one field when two looks are compared
APART = ("origin", "status")   # where it was taken from and how far it is decided are no difference between two things

_STATE: Optional[Path] = None


def _shelves(companion: Path, counts: Dict[str, int]) -> List[Dict[str, Any]]:
    """The kinds that have a shelf: those there is something of, then the empty ones; in each half those with a kit first, in the
    order of the list of kits. ``counts`` is all there is, not what a search has found: a shelf must not leave under his hand."""
    about, spec = kit.known(companion), conveyor.active_spec(companion)
    order = list(about["names"])
    kinds = sorted((k for k in spec["kinds"]), key=lambda k: (not counts.get(k["id"]), k["id"] not in about["parts"],
                                                             order.index(k["id"]) if k["id"] in order else len(order)))
    return [{"id": k["id"], "title": about["names"].get(k["id"], k["title"]), "one": k["title"].split(",")[0], "count": counts.get(k["id"], 0)} for k in kinds]


def shelf(companion: Path, asked: Dict[str, Any]) -> Dict[str, Any]:
    if conveyor.active_spec(companion) is None:
        return {"enabled": False, "shelves": [], "cards": []}
    work = asked.get("work") if asked.get("work") in ("in", "out") else ""
    offset = asked.get("offset") if isinstance(asked.get("offset"), int) and asked["offset"] >= 0 else 0
    limit = min(AT_ONCE, asked["limit"]) if isinstance(asked.get("limit"), int) and asked["limit"] > 0 else AT_ONCE
    kind, q = str(asked.get("kind") or ""), str(asked.get("q") or "")[:200]
    found = cards.listing(companion, q=q, kind=kind, limit=limit, offset=offset, free=False, work=work, fold_looks=True)
    shelves = _shelves(companion, found["of_kind"])
    if shelves and kind not in {s["id"] for s in shelves}:   # no shelf was named, or the way of the project has none such any more
        kind = shelves[0]["id"]
        found = cards.listing(companion, q=q, kind=kind, limit=limit, offset=offset, free=False, work=work, fold_looks=True)
    return {"enabled": True, "shelves": shelves, "kind": kind, **{k: found[k] for k in ("found", "offset", "cards", "problem")}}


def kits(companion: Path, names: Any) -> Dict[str, Any]:
    """What each of these things lacks, for the cards of a shelf."""
    if not isinstance(names, list) or not names or len(names) > AT_ONCE or not all(isinstance(n, str) for n in names):
        raise ValueError(f"names — до {AT_ONCE} вещей")
    out, stamps, known = {}, {}, kit.Kits(companion)
    for name, page in zip(names, cards.pages(companion, names)):
        stamp = next((f for g in page["card"]["groups"] for f in g["fields"] if f["id"] == "status" and f["value"] is not None), None)
        said = card_fields.option(stamp, stamp["value"]) if stamp else {}
        if said.get("look", "draft") != "draft":   # a draft is what a card is from the start: nothing to tell of it
            stamps[name] = {"title": said["title"], "look": said["look"]}
        got = known.of(page["card"], page["thing"])
        out[name] = {k: got[k] for k in ("done", "total", "missing")} if got else None
    return {"kits": out, "stamps": stamps}


def _key(path: str) -> str:
    """The file as the review board names it."""
    return path if path.startswith(conveyor.COMPANION) else f"product:{path}"


def _mark(state: Optional[Path], project: Any, files: Iterable[Dict[str, Any]], trails: Dict[str, Any]) -> str:
    """Put the owner's marks on these files: ``mark: {verdict, comment, at, stale, key}``, ``stale`` — the file was written anew after his
    word, ``key`` — the file the word is kept under. A file handed in lies in every version of the package under another path (``trails``):
    his word goes with it, and a word about what stood in its place before is a word about an older drawing. The answer is why the marks
    could not be read, if they could not."""
    try:
        said = {k: w for k, w in review_board._load_verdicts(state, str(project or "")).items() if w.get("verdict") or str(w.get("comment") or "").strip()}
    except ValueError as exc:
        return str(exc)
    last = lambda paths: max((k for k in map(_key, paths) if k in said), key=lambda k: said[k]["updated_at"], default=None)  # noqa: E731
    for f in files:
        same, before = trails.get(f["path"], ([f["path"]], []))
        key = last(same) or last(before)
        if key:
            word, handed = said[key], f["path"] in trails   # what is handed in is never written over: its version says which drawing it is
            f["mark"] = {"verdict": word["verdict"], "comment": word["comment"], "at": word["updated_at"], "key": key,
                         "stale": key not in map(_key, same) if handed else review_guide.outdated(word, f["time"] / 1000)}
    return ""


def opened(companion: Path, name: Any, state: Optional[Path] = None, project: Any = None) -> Dict[str, Any]:
    page, known = cards.page(companion, str(name or "")), kit.Kits(companion)
    card, thing = page["card"], page["thing"]
    sheet, worn = known.sheet(card, thing), known.worn(card, thing)
    kits = [sheet, *(row["kit"] for table in worn for row in table["rows"])] if sheet else []
    trouble = _mark(state, project, (f for one in kits for part in one["parts"] for f in part["files"] if f["kind"] == "image"), known.trails)
    tall = next((f.get("value") for group in card["groups"] for f in group["fields"] if f["id"] == "height"), None)
    for row in (row for table in worn for row in table["rows"]):
        row["sits"] = fitting.guess(row["name"], row["about"], tall)
    family = _family_bar(companion, card) if card.get("base") or card.get("looks") else []
    return {**page, "kit": known.of(card, thing, near=True), "worn": worn, "sheet": sheet, "family": family, **({"fitting": {**_fitted(companion, card), "height": tall}} if sheet else {}), **({"marks_problem": trouble} if trouble else {}),
            "shelf": known.about["names"].get(card["kind"], card["kind_title"]), "build": bool(thing and build.plan_of(card["kind"]))}


# ---------- the fitting room ----------

def _fitted(companion: Path, card: Dict[str, Any]) -> Dict[str, Any]:
    """The places of a body and where the things of this card sit; a damaged file of them must not keep the whole dossier shut."""
    try:
        return {"places": fitting.for_page(), **fitting.read(companion, card)}
    except ValueError as exc:
        return {"places": fitting.for_page(), "items": [], "from": "", "updated_at": None, "problem": str(exc)}


def fit(companion: Path, asked: Dict[str, Any]) -> Dict[str, Any]:
    """An agent puts one thing on; ``author`` is the agent's name, given by BuildBible."""
    page = cards.page(companion, str(asked.get("name") or ""))
    names = [row["name"] for table in kit.Kits(companion).worn(page["card"], page["thing"]) for row in table["rows"] if _model_of(row)]
    return {"fitting": fitting.propose(companion, page["card"], {**asked, "name": asked.get("thing")}, names, f"agent:{asked.get('author') or 'агент'}")}


def _model_of(row: Dict[str, Any]) -> str:
    return next((f["path"] for part in row["kit"]["parts"] if part["id"] == "mesh" for f in part["files"]), "")


# ---------- the looks ----------

def _stands(thing: Optional[Dict[str, Any]]) -> str:
    """Where a look is: ``out`` — not in work, ``wait`` — the owner is to decide, ``game`` — it is in the engine, ``work``, ``draft``."""
    if not thing:
        return "out"
    state = {s["id"]: s["state"] for s in thing["steps"]}
    if "wait" in state.values():
        return "wait"
    if any(state.get(s) in ("ok", "made") for s in ("in_engine", "in_shot")):
        return "game"
    return "work" if any(s != "no" for s in state.values()) else "draft"


def _look_label(card: Dict[str, Any], base_title: str = "") -> str:
    """Short pill label for a look: explicit ``form_label`` from the source card if present, else title without the base prefix."""
    for extra in card.get("rest") or ():
        if isinstance(extra, dict) and extra.get("name") == "form_label":
            val = str(extra.get("value") or "").strip()
            if val:
                return val
    title = str(card.get("name") or "").strip()
    if base_title and title != base_title and title.casefold().startswith(base_title.casefold()):
        tail = title[len(base_title):].lstrip(" \t—–-:,")
        if tail:
            return tail[0].upper() + tail[1:]
    return title


def _family_bar(companion: Path, card: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compact list of the base and all its looks for the switcher at the top of a dossier."""
    current = card["thing"] or card["source"]
    pages = cards.family(companion, current)
    if len(pages) < 2:
        return []
    base_title = pages[0]["card"]["name"]
    out = []
    for i, one in enumerate(pages):
        c = one["card"]
        ident = c["thing"] or c["source"]
        out.append({"name": ident, "title": c["name"], "label": _look_label(c, "" if i == 0 else base_title), "current": ident == current})
    return out


def looks(companion: Path, name: Any) -> Dict[str, Any]:
    """The wardrobe: the thing itself and its looks, whichever of them is named, with what each lacks and where it is."""
    known, out = kit.Kits(companion), []
    pages = cards.family(companion, str(name or ""))
    base_title = pages[0]["card"]["name"] if pages else ""
    for i, page in enumerate(pages):
        card, thing = page["card"], page["thing"]
        got, sheet = known.of(card, thing), known.sheet(card, thing)
        faces = [f["path"] for part in ("front", "concept", "side") for p in (sheet or {"parts": []})["parts"] if p["id"] == part for f in p["files"]]
        out.append({"name": card["thing"] or card["source"], "title": card["name"], "label": _look_label(card, "" if i == 0 else base_title),
                    "cover": card["cover"] or next(iter(faces), None),
                    "kit": {k: got[k] for k in ("done", "total", "missing")} if got else None, "stands": _stands(thing)})
    return {"looks": out}


def _in_words(field: Dict[str, Any]) -> str:
    """The value of a field in a line; of a table — the names of its rows."""
    value = field["value"]
    if value in (None, [], ""):
        return ""
    if field["type"] == "table":
        return ", ".join(kit.row_words(field, line)[0] for line in value)
    return card_fields.said(field, value, SAID_MAX)


def compare(companion: Path, names: Any) -> Dict[str, Any]:
    """In what two things differ by their cards: ``{fields: [{title, said: [first, second]}]}``; files are compared by eye."""
    if not isinstance(names, list) or len(names) != 2 or not all(isinstance(n, str) and n for n in names) or names[0] == names[1]:
        raise ValueError("Сравнить можно две разные вещи")
    held: List[Dict[str, Any]] = []
    for page in cards.pages(companion, names):
        held.append({f["id"]: (f["title"], _in_words(f)) for g in page["card"]["groups"] for f in g["fields"] if f["type"] != "files" and f["id"] not in APART})
    out = []
    for ident in dict.fromkeys([*held[0], *held[1]]):
        there = [one.get(ident, ("", "")) for one in held]
        if there[0][1] != there[1][1]:
            out.append({"title": there[0][0] or there[1][0], "said": [words for _, words in there]})
    return {"fields": out}


# ---------- the build ----------

def _build(name: str, companion: Path, asked: Dict[str, Any], state: Optional[Path]) -> Dict[str, Any]:
    """The board of a build after what was done to it. ``author`` is put by BuildBible when an agent asks; the owner's page has none."""
    who, card, cell = f"agent:{asked['author']}" if asked.get("author") else build.OWNER, asked.get("name"), asked.get("cell")
    extra: Dict[str, Any] = {}
    if name == "build_input":
        build.set_input(companion, who, card, asked.get("input"), asked.get("file"))
    elif name == "build_about":
        build.set_about(companion, who, card, asked.get("text"))
    elif name == "build_run":
        build.run(companion, who, card, cell, asked.get("params"), state)
    elif name == "build_give":
        build.give(companion, who, card, cell, asked.get("file"), asked.get("note"))
    elif name == "build_stop":
        build.stop(companion, who, card, cell)
    elif name == "build_skip":
        build.skip(companion, card, cell, asked.get("on"))
    elif name == "build_verdict":
        build.verdict(companion, card, cell, asked.get("take"), asked.get("value"), asked.get("comment"), asked.get("again"), asked.get("params"), state)
    elif name == "build_go":
        build.go(companion, who, card, True if asked.get("on") is None else asked["on"])
    elif name == "build_save":
        extra = build.save(companion, card, asked.get("whose"), state)
    elif name == "build_check":
        build.check(companion, card, cell, asked.get("take"), asked.get("check"), state)
    elif name != "build":
        raise ValueError(f"Неизвестное действие: {name}")
    return {"build": build.read(companion, card, state), **extra}


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    _, companion = project_folders(state_dir or _STATE, payload.get("project"))
    if name.startswith("build"):
        return _build(name, companion, payload, state_dir or _STATE)
    if name == "shelf":
        return shelf(companion, payload)
    if name == "kits":
        return kits(companion, payload.get("names"))
    if name == "open":
        return opened(companion, payload.get("name"), state_dir or _STATE, payload.get("project"))
    if name == "looks":
        return looks(companion, payload.get("name"))
    if name == "compare":
        return compare(companion, payload.get("names"))
    if name == "fit":
        return fit(companion, payload)
    if name == "save_fitting":
        card = cards.page(companion, str(payload.get("name") or ""))["card"]
        return {"fitting": fitting.save(companion, card, payload.get("items"), payload.get("gone"))}
    raise ValueError(f"Неизвестное действие: {name}")


def shelf_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: the things of a shelf with the step each stands on."""
    if not answer["enabled"]:
        return {"things": [], "note": "В маршруте проекта нет вещей с карточками"}
    return {"shelves": [{"kind": s["id"], "title": s["title"], "count": s["count"]} for s in answer["shelves"]], "kind": answer["kind"], "found": answer["found"],
            "things": [{"name": c["thing"] or c["source"], "title": c["name"],
                        **({"step": c["work"]["steps"][c["work"]["current"]]["title"], "station": c["work"]["station"]} if c.get("work") else {"in_work": False})}
                       for c in answer["cards"]]}


def open_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: the card in lines, the steps and the kit with the files that speak for it."""
    thing, got = answer["thing"], answer["kit"]
    return {"card": cards.as_text(answer["card"]),
            "steps": [{"step": s["id"], "title": s["title"], "state": s["state"]} for s in thing["steps"]] if thing else [],
            "missing": got["missing"] if got else [],
            "kit": [{"part": p["id"], "title": p["title"], "must": p["must"], "state": p["state"], "files": [f["path"] for f in p["files"][:5]]}
                    for p in got["parts"]] if got else [],
            "worn": [{"name": row["name"], "place": row["sits"]["place"], "model": _model_of(row), "missing": row["kit"]["missing"]} for table in answer["worn"] for row in table["rows"]],
            **({"fitting": {k: answer["fitting"][k] for k in ("items", "from", "problem") if answer["fitting"].get(k)}} if (answer.get("fitting") or {}).get("items") or (answer.get("fitting") or {}).get("problem") else {}),
            **({"sheet": [{"part": p["id"], "title": p["title"], "draw": p.get("say", ""), "state": p["state"],
                           "files": [{"path": f["path"], **({"mark": {k: f["mark"][k] for k in ("verdict", "comment", "stale")}} if f.get("mark") else {})} for f in p["files"][:8]]}
                          for p in answer["sheet"]["parts"]]} if answer.get("sheet") else {})}


def build_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: the stages and every part with what it waits for, its latest takes (``takes_all``: how many there are) and what the program found in them."""
    b = answer["build"]

    def take(t: Dict[str, Any]) -> Dict[str, Any]:
        found = [{"check": k, "status": c["status"], **({"error": c["error"]} if c.get("error") else {}), **(_findings(c["report"]) if c.get("report") else {}), **({"files": {n: f["path"] for n, f in c["files"].items()}} if c.get("files") else {})} for k, c in (t.get("checks") or {}).items()]
        return {"take": t["id"], "status": t["status"], "by": t["by"], **({"job": t["job"]} if t["job"] else {}), "files": {n: f["path"] for n, f in t["files"].items()},
                **{k: t[k] for k in ("comment", "note", "error", "stale") if t.get(k)}, **({"found": found} if found else {})}

    return {"title": f"{b['title']}: {b['name']}", "about": b["about"], "inputs": {k: {"title": v["title"], "file": (v["file"] or {}).get("ref")} for k, v in b["inputs"].items()},
            "stages": [{"stage": s["id"], "title": s["title"], "state": s["state"]} for s in b["stages"]], "now": b["now"], **({"goes": b["go"]} if b["go"] else {}),
            "cells": [{"cell": c["id"], "title": c["title"], "stage": c["stage"], "state": c["state"], "must": c["must"], "operation": c["operation"],
                       **({"problem": b["operations"][c["operation"]]["problem"]} if b["operations"][c["operation"]]["problem"] else {}),
                       **({"waits_for": c["lacks"]} if c["lacks"] else {}), "takes_all": len(c["takes"]), "takes": [take(t) for t in c["takes"][-LATEST:]]} for c in b["cells"].values()]}


def _findings(report: Dict[str, Any]) -> Dict[str, Any]:
    """A check in few words: how it ended and what is wrong; the pictures and the numbers are in its files."""
    poses = [{"pose": p["title"], "state": p["state"], "marks": [m["text"] for m in p["marks"]]} for p in report.get("poses", ()) if p.get("marks")]
    chapters = [{"chapter": c["title"], "at": c["at"], "state": c["state"], "marks": [f"{m['title']}, {m['at']} с" for m in c["marks"]]} for c in report.get("chapters", ())]
    return {"state": report.get("state"), "wrong": [*report.get("wrong", ()), *(report.get("skeleton") or {}).get("wrong", ())], **({"poses": poses} if poses else {}),
            **({"chapters": chapters, "notes": report.get("notes", [])} if chapters else {})}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Досье",
        about="Персонажи, предметы и другие вещи проекта: этапы сборки, модель, материалы, характер и история на одной странице. "
              "Чего не хватает до готового комплекта, считается по файлам.",
        operations=[], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Досье",
        action_fn=action, kept_actions=("shelf", "kits"), guide=GUIDES / "dossier.md",
        agent_actions={
            "shelf": jobs.AgentAction(
                "вещи одной полки и шаг, на котором стоит каждая",
                {"kind": "полка из ответа, необязательно", "q": "слово в имени, необязательно", "work": "in — в работе, out — ещё не начатые", "offset": "с какой записи, необязательно"},
                narrow="Назови полку или слово.", view=shelf_view),
            "open": jobs.AgentAction(
                "досье одной вещи: карточка, шаги, что есть и чего не хватает до комплекта ей и тому, что она надевает; sheet — лист для художника: "
                "что нарисовать и что владелец сказал о каждой картинке; fitting — где на модели сидит каждая вещь",
                {"name": "name из ответа shelf"}, view=open_view),
            "looks": jobs.AgentAction("облики вещи: чего не хватает каждому и где он", {"name": "name из ответа shelf"}),
            "fit": jobs.AgentAction(
                "надеть одну вещь на модель персонажа или поправить свою: владелец увидит её в примерочной. То, что поставил он сам, не двигается",
                {"name": "name из ответа shelf", "thing": "имя вещи из worn, слово в слово", "place": "место: " + ", ".join(p["id"] for p in fitting.for_page()),
                 "at": "[x, y, z] — где стоит ноль файла вещи, в единицах и осях модели персонажа; Y вверх, а куда смотрит лицо, проверь по модели: обычно к +Z",
                 "turn": "[x, y, z] в градусах, R = Rx·Ry·Rz", "size": "во сколько раз вещь больше, чем в своём файле",
                 "body": "{tall, floor} — рост и низ модели, по которой считал, в её единицах, необязательно: с ними место переедет на новую модель", "bone": "кость, к которой крепится, необязательно", "on": "false — снята, необязательно"}, author="author"),
            "build": jobs.AgentAction(
                "доска сборки персонажа от картинки до файла для игры: этапы, части, их дубли, чего ждёт каждая и что нашла программа. Оценку дублям ставит только владелец",
                {"name": "name из ответа shelf"}, view=build_view),
            "build_input": jobs.AgentAction(
                "дать сборке исходную картинку, готовую модель или модель со скелетом. То, что выбрал владелец, не заменяется",
                {"name": "name из ответа shelf", "input": "picture, model, rigged или motion", "file": "ассет имя@sha256 из import_asset"}, view=build_view, author="author"),
            "build_run": jobs.AgentAction(
                "сделать ещё один дубль части из того, что сейчас стоит в её источниках; он ждёт слова владельца",
                {"name": "name из ответа shelf", "cell": "cell из ответа build", "params": "поля операции, необязательно: они видны в list_operations"}, view=build_view, author="author"),
            "build_give": jobs.AgentAction(
                "поставить в часть файл, сделанный вне BuildBible; он ждёт слова владельца",
                {"name": "name из ответа shelf", "cell": "cell из ответа build", "file": "ассет имя@sha256 из import_asset", "note": "чем и как сделан"}, view=build_view, author="author"),
            "build_go": jobs.AgentAction(
                "сделать всё, чего ещё нет, часть за частью до файла для игры, или остановиться (on: false). Каждый дубль ждёт слова владельца",
                {"name": "name из ответа shelf", "on": "false — остановиться; без него доска делает дальше"}, view=build_view, author="author"),
            "build_check": jobs.AgentAction(
                "осмотреть дубль ещё раз, если программа не закончила осмотр (в found у него status failed, cancelled или interrupted)",
                {"name": "name из ответа shelf", "cell": "cell из ответа build", "take": "take из ответа build", "check": "check из found этого дубля"}, view=build_view),
            "build_stop": jobs.AgentAction("остановить то, что ты сама запустила в этой части", {"name": "name из ответа shelf", "cell": "cell из ответа build"}, view=build_view, author="author"),
        }))
    return []
