"""What the page of the wizard is made of: the owner's phrase read into answers, answers laid over one another,
groups of cards, a guess of the kind, and the route the answers make.

Everything here is a pure function of the data (``wizard_catalog``) and of what the caller sends. An answer may
come from the owner's click, from his phrase, from the project's files or with another card, and the page says
which. The later the source in this list, the weaker it is.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from ..tracks.service import AddedStage, FULL, ProductionTracks, TrackLink
from .wizard_catalog import LATER, Option, Question, Speech, chosen_of, is_open, level, picked_ids, shaped

OWN_STAGE = re.compile(r"own:[a-z][a-z0-9_]{0,40}")
MANY_PARTS = "несколько частей"
OWN_LABEL = "ваш этап"
RARE = 0.3  # a fact fewer projects have is shown under «ещё»
Answers = Dict[str, Dict[str, Any]]


# ---------------------------------------------------------------- the phrase

class Hit(NamedTuple):
    question: Question
    option: Option
    start: int
    end: int
    size: int  # letters of the word itself: the longer word wins over the one inside it
    weak: bool


@lru_cache(maxsize=4096)
def word_pattern(word: str) -> "re.Pattern[str]":
    """A word of the data: ``stem*`` or an exact form, several words in a row are allowed."""
    parts = word.casefold().replace("ё", "е").split()
    body = r"\s+".join(re.escape(p[:-1]) + r"\w*" if p.endswith("*") else re.escape(p) for p in parts)
    return re.compile(r"(?<!\w)" + body + ("" if word.endswith("*") else r"(?![\w-])"))


def _hits(questions: Iterable[Question], text: str) -> List[Hit]:
    hits = [Hit(q, o, m.start(), m.end(), len(word.replace("*", "")), weak)
            for q in questions for o in q.options
            for weak, words in ((False, o.words), (True, o.hints)) for word in words
            for m in word_pattern(word).finditer(text)]
    longest = [h for h in hits
               if not any(b.start <= h.start and b.end >= h.end and b.size > h.size for b in hits)]
    return sorted(longest, key=lambda h: (h.start, h.weak))


def _refused(hits: Sequence[Hit], text: str, speech: Speech) -> Set[int]:
    """Where the words with «без», «не» before them start; «без музыки и врагов» refuses both."""
    ends = {}
    for h in hits:
        ends[h.start] = max(h.end, ends.get(h.start, 0))
    last_word = re.compile(r"(?:^|\s)(\S+)\s+$")
    refused: Set[int] = set()
    previous = None
    for start in sorted(ends):
        before = last_word.search(text[:start])
        between = text[ends[previous]:start].strip() if previous is not None else None
        if (before and before.group(1) in speech.no) or (previous in refused and between in speech.both):
            refused.add(start)
        previous = start
    return refused


def _described(hits: Sequence[Hit], text: str, parts: Optional[Question]) -> Set[int]:
    """Where a word only says what the part right before it is about: «реклама приложения» is a film and not an
    app as well. Only words side by side count, and not parts of which one covers the other."""
    if parts is None:
        return set()
    out: Set[int] = set()
    last: Optional[Tuple[int, str, str]] = None  # where the previous part word ends, its part, the part it describes
    for h in hits:
        above = h.question.when.get(parts.id, ())
        part = h.option.id if h.question.id == parts.id else above[0] if len(above) == 1 else None
        if part is None or h.weak:
            continue
        told = ""
        if last and h.start >= last[0] and not text[last[0]:h.start].strip() and part != (last[2] or last[1]):
            whole = last[2] or last[1]
            if part not in parts.option(whole).covers and whole not in parts.option(part).covers:
                told = whole
                out.add(h.start)
        last = (h.end, part, told)
    return out


def hear(questions: List[Question], phrase: Optional[str], speech: Speech) -> Answers:
    """The answers the owner's phrase already gives: ``{question: {"options", "some", "not"}}``.

    The first thing named is the base, what comes after «с элементами» is mixed in as elements. Another part named
    right after the first one, with no «и», «с» or «для» between them, only describes it. A word of a
    question that is not open yet opens it when the data says so (``implies_parent``). A weak word counts when
    its question is open anyway, or when nothing was recognised before it: «часы от батареи» is a device,
    «игра про часы» is not.
    """
    text = (phrase or "").casefold().replace("ё", "е")
    if not text.strip():
        return {}
    by_id = {q.id: q for q in questions}
    all_hits = _hits(questions, text)
    refused = _refused(all_hits, text, speech)
    parts = next((q for q in questions if q.mix == "parts"), None)
    described = _described(all_hits, text, parts)
    hits = [h for h in all_hits if h.start not in refused | described]
    picked: Dict[str, Dict[str, int]] = {}
    taken: Set[int] = set()

    def imply(q: Question, start: int) -> bool:
        for parent, options in q.when.items():
            if picked.get(parent, {}).keys() & set(options):
                continue
            above = by_id[parent]
            named = above.mix != "parts" and any(h.question.id == parent and not h.weak for h in hits)
            if named or len(options) != 1:
                return False  # the parent has its own answer in the phrase, or the word does not say which
            if not is_open(above, picked) and not imply(above, start):
                return False
            picked.setdefault(parent, {})[options[0]] = start
        return True

    def take(h: Hit) -> None:
        picked.setdefault(h.question.id, {}).setdefault(h.option.id, h.start)
        taken.add(h.start)

    def spread() -> None:
        """Everything that belongs to the questions open by now."""
        grew = True
        while grew:
            grew = False
            for h in hits:
                known = h.option.id in picked.get(h.question.id, {})
                if not known and is_open(h.question, picked) and (h.question.when or not h.weak):
                    take(h)
                    grew = True

    spread()
    for weak in (False, True):
        for h in hits:
            if h.weak != weak or h.option.id in picked.get(h.question.id, {}) or h.start in taken:
                continue
            if weak and any(start < h.start for start in taken):
                continue
            if h.question.implies_parent and h.question.when:
                if not imply(h.question, h.start):
                    continue
            elif h.question.when:
                continue
            take(h)
            spread()

    if parts and len(picked.get(parts.id, {})) == 2:
        for one in list(picked[parts.id]):
            for other in parts.option(one).covers:
                named = any(set(q.when.get(parts.id, ())) == {other} and picked.get(q.id) for q in questions)
                if other in picked[parts.id] and not named:
                    del picked[parts.id][other]

    heard: Answers = {}
    for q in questions:
        order = sorted(picked.get(q.id, {}).items(), key=lambda item: item[1])
        ids = [oid for oid, _ in order] if q.several else [oid for oid, _ in order][:1]
        no = [o.id for o in q.options if q.layered and o.id not in ids
              and any(h.start in refused and h.question.id == q.id and h.option.id == o.id for h in all_hits)]
        if not ids and not no:
            continue
        some = []
        for (_, before), (oid, start) in zip(order, order[1:]):
            gap = text[before:start]
            if q.mix == "blend" and any(word_pattern(word).search(gap) for word in speech.some):
                some.append(oid)
        heard[q.id] = {"options": ids, "some": some, "not": no}
    return heard


def told_anew(questions: List[Question], given: Answers, before: Answers, now: Answers) -> Answers:
    """The owner's clicks after he edited the phrase: what the new words say wins over an older click,
    a word that is gone takes nothing away."""
    out = dict(given)
    for q in questions:
        said, mine = now.get(q.id), given.get(q.id)
        if said is None or mine is None or said == before.get(q.id):
            continue
        if q.layered:
            on = [i for i in picked_ids(mine) if i not in said["not"]]
            if "not" in mine:
                out[q.id] = {"options": on, "not": [i for i in mine["not"] if i not in said["options"]]}
            elif not set(said["options"]) <= set(on):
                out[q.id] = {"options": on, "not": []}
        elif not set(said["options"]) <= set(picked_ids(mine)):
            del out[q.id]
    return out


# ---------------------------------------------------------------- answers over one another

class Origin(NamedTuple):
    by: str  # owner, phrase, card or files
    source: str = ""  # the card that brought it


def lay(questions: List[Question], given: Answers, heard: Answers,
        proof: Callable[[Option], List[str]]) -> Tuple[Answers, Dict[str, Dict[str, Origin]]]:
    """The answers in force and where each tick comes from.

    A question the owner answered is his, a cleared one stays cleared. Otherwise the phrase answers it, otherwise the files, when they prove
    exactly one option (all of them, where several may apply). Facts add up: the owner's ticks, the phrase, the
    files and what the chosen cards bring, without what the owner unticked. An answer of an earlier pass, which
    has no list of unticked facts, stands as it was.
    """
    answers: Answers = {}
    origins: Dict[str, Dict[str, Origin]] = {}

    def settle(q: Question, brought: Dict[str, str]) -> Optional[Tuple[Dict[str, Any], Dict[str, Origin]]]:
        mine, said = given.get(q.id), heard.get(q.id)
        if q.layered and not (mine and "not" not in mine and picked_ids(mine)):
            unticked = set((mine or {}).get("not", ()))
            found: Dict[str, Origin] = {}
            for o in q.options:
                ref = f"{q.id}:{o.id}"
                if o.id in picked_ids(mine):
                    found[o.id] = Origin("owner")
                elif o.id in unticked or (said and o.id in said["not"]):
                    continue
                elif said and o.id in said["options"]:
                    found[o.id] = Origin("phrase")
                elif ref in brought:
                    found[o.id] = Origin("card", brought[ref])
                elif proof(o):
                    found[o.id] = Origin("files")
            if not found and not unticked:
                return (mine, {}) if mine and ("own" in mine or LATER in mine) else None
            return shaped(q, list(found), off=unticked or None), found
        if mine:  # "later" too: the owner cleared it
            return mine, {i: Origin("owner") for i in picked_ids(mine)}
        if said and said["options"]:
            return shaped(q, said["options"], said["some"]), {i: Origin("phrase") for i in said["options"]}
        proven = [o.id for o in q.options if proof(o)]
        if proven and (len(proven) == 1 or (q.multi and q.mix is None)):
            return shaped(q, proven), {i: Origin("files") for i in proven}
        return None

    for _ in range(len(questions) + 2):  # an answer may open a question, a fact comes with a card: until it settles
        chosen = chosen_of(answers)
        brought: Dict[str, str] = {}
        for _, o, _ in in_force(questions, answers):
            for ref in o.has:
                brought.setdefault(ref, o.title)
        fresh: Answers = {}
        marks: Dict[str, Dict[str, Origin]] = {}
        for q in questions:
            if is_open(q, chosen):
                done = settle(q, brought)
                if done:
                    fresh[q.id], marks[q.id] = done
        if fresh == answers:
            return answers, marks
        answers, origins = fresh, marks
    return answers, origins


def in_force(questions: Iterable[Question], answers: Answers) -> List[Tuple[Question, Option, str]]:
    """The chosen options as ``(question, option, level)``: questions in the order of the data, the base first."""
    return [(q, q.option(oid), level(q, answers[q.id], oid))
            for q in questions if q.id in answers for oid in picked_ids(answers[q.id])]


def answer_text(q: Question, answer: Dict[str, Any]) -> str:
    """An answer in words: «Стратегия + Головоломка (элементы)»."""
    ids = picked_ids(answer)
    if ids:
        titles = [q.option(i).title + (" (элементы)" if level(q, answer, i) == "some" else "") for i in ids]
        return (" + " if q.mix else ", ").join(titles)
    return answer.get("own") or ("пока не знаю" if LATER in answer else "")


def _lower(title: str) -> str:
    """A title inside a sentence; «3D-печать», «КОМПАС» and names in Latin letters stay as they are."""
    return title[0].lower() + title[1:] if re.match(r"[А-ЯЁ](?:[а-яё]|\b)", title) else title


def understood(questions: List[Question], heard: Answers) -> str:
    """The phrase as it was understood, in one line; empty when no word of it is known."""
    parts = next((q for q in questions if q.mix == "parts" and q.id in heard), None)
    if parts is None:
        return ""
    said = []
    for oid in heard[parts.id]["options"]:
        words = _lower(parts.option(oid).title)
        for q in questions:
            if q.place == "which" and oid in q.when.get(parts.id, ()) and heard.get(q.id, {}).get("options"):
                some = heard[q.id]["some"]
                words += ": " + " + ".join(_lower(q.option(i).title) + (" (элементы)" if i in some else "")
                                           for i in heard[q.id]["options"])
        said.append(words)
    text = "; ".join(said) if any(":" in s for s in said) else " + ".join(said)
    more = [_lower(q.option(i).title) for q in questions if q.id in heard and q.place in ("facts", "details")
            for i in heard[q.id]["options"]]
    no = [_lower(q.option(i).title) for q in questions if q.id in heard for i in heard[q.id]["not"]]
    return text + (f". Ещё: {', '.join(more)}" if more else "") + (f". Не нужно: {', '.join(no)}" if no else "")


# ---------------------------------------------------------------- the page

def _faces(questions: List[Question], answers: Answers) -> Tuple[List[Option], List[Option], Optional[Question]]:
    """Whose habits order the facts: the chosen kinds, or every kind of a part that has none chosen yet.
    Then every kind the chosen parts could have, and the open question about the kind of the base."""
    now, possible, undecided = [], [], None
    base = next((picked_ids(answers.get(q.id))[:1] for q in questions if q.mix == "parts"), [])
    for q in questions:
        if q.place != "which" or not is_open(q, chosen_of(answers)):
            continue
        ids = picked_ids(answers.get(q.id))
        possible += q.options
        now += [q.option(i) for i in ids] or q.options
        if not ids and undecided is None and any(set(base) & set(options) for options in q.when.values()):
            undecided = q
    return now, possible, undecided


def groups(questions: List[Question], answers: Answers, origins: Dict[str, Dict[str, Origin]],
           proof: Callable[[Option], List[str]], here: Callable[[Option], bool],
           brings: Callable[[Option], List[str]]) -> List[Dict[str, Any]]:
    """The open questions as groups of cards, in the order of the page: the parts, their kinds, the facts, what
    agents ask, the details."""
    chosen = chosen_of(answers)
    faces, possible, undecided = _faces(questions, answers)
    parts = next((q for q in questions if q.mix == "parts"), None)
    base = set(picked_ids(answers.get(parts.id))[:1]) if parts else set()

    def place(q: Question) -> str:
        if q.origin == "agent":
            return "agent"
        if q.place == "which" and parts and parts.id in q.when and not base & set(q.when[parts.id]):
            return "details"  # the kind of a part that is not the base
        return q.place

    def rate(option_set: Iterable[Option], ref: str) -> float:
        return max((o.usual.get(ref, 0.0) for o in option_set), default=0.0)

    order = {name: i for i, name in enumerate(("what", "which", "facts", "agent", "details"))}
    out = []
    for q in questions:
        if not is_open(q, chosen):
            continue
        answer = answers.get(q.id, {})
        ids, marks = picked_ids(answer), origins.get(q.id, {})
        cards = []
        for o in q.options:
            ref, on = f"{q.id}:{o.id}", o.id in ids
            mark = marks.get(o.id)
            adds = [text for text in brings(o) if text.casefold() != o.title.casefold()]
            card = {"id": o.id, "title": o.title, "note": o.note, "level": level(q, answer, o.id) if on else None,
                    "by": mark.by if on and mark else None, "from": mark.source if on and mark else "",
                    "found": proof(o), "adds": adds, "here": q.program and here(o)}
            if q.layered:
                if possible and not on and not rate(possible, ref):
                    continue  # nobody among such projects has it
                if not on and undecided is None and not brings(o):
                    continue  # it could only help to tell the kind, and the kind is chosen
                card["helps"] = undecided is not None and not brings(o)
                card["usual"] = rate(faces, ref)
                card["more"] = not on and bool(faces) and card["usual"] < RARE
            cards.append(card)
        if q.layered:
            cards.sort(key=lambda c: -c["usual"])  # stable: equal ones keep the order of the data
        if cards:
            out.append({"id": q.id, "text": q.text, "why": q.why, "place": place(q), "mix": q.mix,
                        "multi": q.several, "layered": q.layered, "origin": q.origin, "agent": q.agent,
                        "own": answer.get("own"), "later": LATER in answer, "options": cards})
    out.sort(key=lambda g: order[g["place"]])
    return out


def guess(questions: List[Question], answers: Answers, origins: Dict[str, Dict[str, Origin]]) -> Optional[Dict[str, Any]]:
    """What the ticked facts look like, while the kind of the base is not chosen: at most two kinds, and the
    mix of both when their signs are all there."""
    _, _, q = _faces(questions, answers)
    if q is None:
        return None
    yes = {f"{f.id}:{oid}" for f in questions if f.layered for oid, mark in origins.get(f.id, {}).items()
           if mark.by != "card"}
    no = {f"{f.id}:{oid}" for f in questions if f.layered for oid in answers.get(f.id, {}).get("not", ())}
    if not yes:
        return None

    def share(o: Option) -> float:
        value = 1.0
        for ref in (*yes, *no):
            p = min(.97, max(.03, o.usual.get(ref, 0.0)))
            value *= p if ref in yes else 1 - p
        return value

    weights = {o.id: share(o) for o in q.options if o.usual}
    total = sum(weights.values())
    if not total:
        return None
    best = [q.option(oid) for oid, w in sorted(weights.items(), key=lambda item: -item[1])[:2] if w / total > .1]
    offers = [{"title": _lower(o.title), "answer": {"option": o.id}} for o in best]
    if len(best) == 2 and all(o.signs and o.signs[0] in yes for o in best):
        offers.append({"title": " + ".join(_lower(o.title) for o in best),
                       "answer": {"options": [o.id for o in best], "some": [best[1].id]}})
    return {"question": q.id, "offers": offers} if offers else None


# ---------------------------------------------------------------- the route

def route_choice(raw: Optional[Dict[str, Any]], size: int) -> Dict[str, Any]:
    """The owner's say about the route: its size, the stages he took out and his own ones."""
    raw = raw if isinstance(raw, dict) else {}
    cut = [i for i in raw.get("cut") or [] if isinstance(i, str)]
    own, seen = [], set()
    for item in raw.get("own") or []:
        if not isinstance(item, dict) or not isinstance(item.get("title"), str) or not item["title"].strip():
            continue
        if not isinstance(item.get("id"), str) or not OWN_STAGE.fullmatch(item["id"]) or item["id"] in seen:
            raise ValueError("Свой этап записан неверно: нужны id вида own:stage_1 и название")
        seen.add(item["id"])
        own.append({"id": item["id"], "title": item["title"].strip()[:120]})
    return {"size": raw["size"] if raw.get("size") in (1, 2, 3) else size, "cut": list(dict.fromkeys(cut))[:100], "own": own[:30]}


def route_spec(picks: List[Tuple[Question, Option, str]], tracks: List[str], choice: Dict[str, Any]) -> Dict[str, Any]:
    """What the answers make of the directions, as arguments of ``ProductionTracks.preview`` and ``set_route``.

    The base gets the chosen size, the other parts are one size shorter. An answer mixed in as elements adds
    things to do and no stage of its own."""
    base = tracks[0]
    sizes = {t: choice["size"] if t == base else max(1, choice["size"] - 1) for t in tracks}
    added: Dict[str, AddedStage] = {}
    titles: Dict[str, str] = {}
    links: List[TrackLink] = []
    cut = list(choice["cut"])
    for q, o, how in picks:
        for stage in o.effects.stages:
            track = stage.id.split(":")[0]
            if how != "some" and sizes.get(track, 0) >= stage.min_size:
                added.setdefault(stage.id, AddedStage(id=stage.id, title=stage.title, after=stage.after,
                                                      evidence_types=stage.evidence))
        if how != "some":
            for sid, title in o.effects.replaces.items():
                titles.setdefault(sid, title)
        if q.mix == "parts" and how != "base":
            for other, follow in o.follows.items():
                role = next((l for p, x, l in picks if p.id == q.id and x.id == other), None)
                if role is None or not o.effects.tracks:
                    continue
                cut += follow.skip
                if role != "base":  # after the base every part begins anyway
                    cut += follow.instead
                    first = ProductionTracks().stage_ids(o.effects.tracks[0])[0]
                    links.append(TrackLink(from_stage=follow.after, to_stage=first))
    join = next((o.join for q, o, how in picks if o.join and base in o.effects.tracks), None)
    if join and len(tracks) > 1:
        added[join.id] = AddedStage(id=join.id, title=join.title, after=join.after, before=join.before, joins=tracks[1:])
    return {"track_ids": tracks, "links": links, "sizes": sizes, "cut": list(dict.fromkeys(cut)),
            "added": [*added.values(), *(AddedStage(**s) for s in choice["own"])], "titles": titles}


def _plan(service: ProductionTracks, spec: Dict[str, Any], goal: str = "project wizard") -> List[Dict[str, Any]]:
    rest = {key: value for key, value in spec.items() if key not in ("track_ids", "links")}
    return service.preview(goal, spec["track_ids"], spec["links"], **rest)["stages"]


def route_rows(service: ProductionTracks, spec: Dict[str, Any], picks: List[Tuple[Question, Option, str]],
               choice: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The stages with what to do at each and which answer that comes from, then the stages the owner took out.

    A thing to do at a stage the chosen size leaves out goes to the nearest later stage that stays."""
    stages = _plan(service, spec)
    ids = {s["id"] for s in stages}
    base = spec["track_ids"][0]
    todo: Dict[str, List[Dict[str, Any]]] = {i: [{"text": t} for t in service.stage_todo(i)] for i in ids}
    source: Dict[str, str] = {s["id"]: OWN_LABEL for s in choice["own"]}
    renamed: Dict[str, str] = {}
    original = {sid: next((s["title"] for s in service.preview("titles", [track])["stages"] if s["id"] == sid), "")
                for track in spec["track_ids"] for sid in spec["titles"] if sid.startswith(track + ":")}

    def home(sid: str) -> Optional[str]:
        order = service.stage_ids(sid.split(":")[0])
        if sid not in order:
            return sid if sid in ids else None
        stay = [i for i in order if i in ids]
        return next((i for i in stay if order.index(i) >= order.index(sid)), stay[-1] if stay else None)

    def add(sid: str, items: Iterable[str], title: str) -> None:
        at = home(sid)
        if at is not None:
            known = {row["text"] for row in todo[at]}
            todo[at] += [{"text": text, "from": title} for text in items if text not in known]

    for q, o, how in picks:
        if q.mix == "parts" and how != "base":
            for track in o.effects.tracks:
                source.update({i: o.title for i in ids if i.startswith(track + ":")})
            for sid, items in o.as_part.items():
                add(sid, items, o.title)
    for q, o, how in picks:
        for stage in o.effects.stages:
            if stage.id in ids and how != "some":
                source[stage.id] = o.title
                todo[stage.id] += [{"text": text} for text in stage.todo]
        for sid, items in o.effects.todo.items():
            add(sid, items, o.title)
        for sid in o.effects.replaces:
            if sid in ids and how != "some":
                renamed.setdefault(sid, o.title)
        if o.join and o.join.id in ids:
            source[o.join.id] = MANY_PARTS
            todo[o.join.id] = [{"text": text} for text in o.join.todo]
    rows = []
    for s in stages:
        row = {"id": s["id"], "title": s["title"], "terminal": s["terminal"], "track": s["track_id"],
               "side": s["track_id"] != base or (s["id"] in source and source[s["id"]] not in (OWN_LABEL, MANY_PARTS)),
               "from": renamed.get(s["id"]) or source.get(s["id"], ""), "todo": todo[s["id"]]}
        if s["id"] in renamed:
            row["was"] = original.get(s["id"], "")
        rows.append(row)
    gone = []
    if choice["cut"]:
        skipped = [i for i in spec["cut"] if i not in choice["cut"]]
        whole = _plan(service, {**spec, "cut": skipped})
        gone = [{"id": s["id"], "title": s["title"]} for s in whole if s["id"] in choice["cut"]]
    return rows, gone


__all__ = ["FULL", "Origin", "answer_text", "groups", "guess", "hear", "in_force", "lay", "route_choice", "route_rows",
           "route_spec", "told_anew", "understood"]
