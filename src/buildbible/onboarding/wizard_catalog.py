"""The data of the project wizard: ``catalog/wizard.json`` as models, checked against what it names.

Nothing here knows a product: questions, words and tools are data. The engine is ``wizard.py``, the page made
of the answers is ``wizard_page.py``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..tracks.service import IDENTIFIER, ProductionTracks
from .detect import load_detectors

BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "wizard.json"
QUALIFIED = r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$"
LATER = "later"
FACTS = "facts"


class Stage(BaseModel):
    """A stage an answer puts into the route: from the size of the track ``min_size`` on."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=QUALIFIED)
    title: str = Field(min_length=1, max_length=120)
    after: str = Field(pattern=QUALIFIED)
    min_size: int = Field(default=2, ge=1, le=3)
    evidence: List[str] = Field(default_factory=lambda: ["owner_decision"], min_length=1)
    todo: List[str] = Field(default_factory=list)


class Join(BaseModel):
    """Where the other parts of the project join the one that is its base."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=QUALIFIED)
    title: str = Field(min_length=1, max_length=120)
    after: str = Field(pattern=QUALIFIED)
    before: str = Field(pattern=QUALIFIED)
    todo: List[str] = Field(default_factory=list)


class Follow(BaseModel):
    """A part made from another part: it starts after that stage and does without some of its own, and that
    part, when it is not the base, does without the stages this one stands for (``instead``)."""
    model_config = ConfigDict(extra="forbid")
    after: str = Field(pattern=QUALIFIED)
    skip: List[str] = Field(default_factory=list)
    instead: List[str] = Field(default_factory=list)


class Effects(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tracks: List[str] = Field(default_factory=list)
    needs: List[str] = Field(default_factory=list)
    mechanisms: List[str] = Field(default_factory=list)
    tools: List[str] = Field(default_factory=list)  # IDs of ready-made catalog candidates
    handy: List[str] = Field(default_factory=list)  # needs such projects usually have, only offered
    stages: List[Stage] = Field(default_factory=list)
    todo: Dict[str, List[str]] = Field(default_factory=dict)  # stage -> what to do there
    replaces: Dict[str, str] = Field(default_factory=dict)  # stage -> its title in such a project


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=160)
    effects: Effects = Field(default_factory=Effects)
    # Detector IDs (catalog/detectors.json) whose component proves this option in an existing project.
    detected_by: List[str] = Field(default_factory=list)
    words: List[str] = Field(default_factory=list)  # what names the option in the owner's phrase
    hints: List[str] = Field(default_factory=list)  # weak words: see wizard_page.hear
    has: List[str] = Field(default_factory=list)  # facts ("question:option") the option brings with it
    usual: Dict[str, float] = Field(default_factory=dict)  # fact -> how often such projects have it
    signs: List[str] = Field(default_factory=list)  # facts that together point to this option
    covers: List[str] = Field(default_factory=list)
    follows: Dict[str, Follow] = Field(default_factory=dict)
    as_part: Dict[str, List[str]] = Field(default_factory=dict)  # stage -> what to do when it is not the base
    join: Optional[Join] = None


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=IDENTIFIER)
    text: str = Field(min_length=1, max_length=300)
    why: str = ""
    weight: int = 50
    when: Dict[str, List[str]] = Field(default_factory=dict)
    options: List[Option] = Field(min_length=2)
    # Several options may apply at once (a program run on a computer AND in a browser).
    # Their effects are merged; one picked option keeps the single-answer shape.
    multi: bool = False
    # Several options in the order they were ticked, the first one is the base: whole parts of a project
    # ("parts"), or kinds mixed into one another ("blend"), as elements or on a par.
    mix: Optional[Literal["parts", "blend"]] = None
    place: Literal["what", "which", "facts", "details"] = "details"
    implies_parent: bool = False  # a word of this question opens it
    program: bool = False  # its options are programs: the page says which of them are on this computer
    otherwise: Effects = Field(default_factory=Effects)  # while it is open and its answer asks for no tool
    origin: Literal["data", "agent"] = "data"
    agent: Optional[str] = None  # the agent that proposed it (origin "agent")

    @property
    def several(self) -> bool:
        return self.multi or self.mix is not None

    @property
    def layered(self) -> bool:
        """Ticks that come from several places at once: the owner, the phrase, the files, other cards."""
        return self.place == FACTS and self.multi

    def option(self, option_id: str) -> Optional[Option]:
        return next((o for o in self.options if o.id == option_id), None)

    @model_validator(mode="after")
    def unique_options(self):
        ids = [o.id for o in self.options]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Question '{self.id}' has duplicate options")
        return self


class Mechanism(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1)
    kind: Literal["screen", "workbench", "check", "journal"]
    project_section: Optional[str] = Field(default=None, min_length=1)
    section_hint: str = ""
    section_existing: bool = False
    section_detected_by: List[str] = Field(default_factory=list)


class Speech(BaseModel):
    """Words of the language that change the word after them."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    no: List[str] = Field(default_factory=list, alias="not")
    both: List[str] = Field(default_factory=list, alias="and")
    some: List[str] = Field(default_factory=list)


class WizardCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bb.wizard/1"]
    about: str = ""
    speech: Speech = Field(default_factory=Speech)
    examples: List[str] = Field(default_factory=list)  # phrases offered to try
    mechanisms: Dict[str, Mechanism]
    questions: List[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def references(self):
        by_id = {q.id: q for q in self.questions}
        if len(by_id) != len(self.questions):
            raise ValueError("Duplicate question IDs")
        facts = {f"{q.id}:{o.id}" for q in self.questions if q.layered for o in q.options}
        for q in self.questions:
            for parent, options in q.when.items():
                if parent not in by_id or parent == q.id:
                    raise ValueError(f"Question '{q.id}' depends on unknown question '{parent}'")
                known = {o.id for o in by_id[parent].options}
                if not options or not set(options) <= known:
                    raise ValueError(f"Question '{q.id}' depends on unknown options of '{parent}'")
            siblings = {o.id for o in q.options}
            for effects, name in [(q.otherwise, f"{q.id}:otherwise"), *((o.effects, f"{q.id}:{o.id}") for o in q.options)]:
                unknown = set(effects.mechanisms) - set(self.mechanisms)
                if unknown:
                    raise ValueError(f"{name} switches on unknown mechanisms {sorted(unknown)}")
            for o in q.options:
                unknown = {*o.has, *o.signs, *o.usual} - facts
                if unknown:
                    raise ValueError(f"{q.id}:{o.id} names unknown facts {sorted(unknown)}")
                unknown = {*o.covers, *o.follows} - siblings
                if unknown:
                    raise ValueError(f"{q.id}:{o.id} names unknown options {sorted(unknown)}")
        return self


def _stages_named(option: Option) -> Iterable[str]:
    yield from (s.after for s in option.effects.stages)
    yield from (*option.effects.todo, *option.effects.replaces, *option.as_part)
    if option.join:
        yield from (option.join.after, option.join.before)
    for follow in option.follows.values():
        yield from (follow.after, *follow.skip, *follow.instead)


def load_catalog(path: Path = BUILTIN, tracks: Optional[ProductionTracks] = None) -> WizardCatalog:
    catalog = WizardCatalog.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))
    tracks = tracks or ProductionTracks()
    known = {t["id"] for t in tracks.list_tracks()}
    stages = {sid for t in known for sid in tracks.stage_ids(t)}
    detectors = {d["id"] for d in load_detectors()}
    for mid, mechanism in catalog.mechanisms.items():
        unknown = set(mechanism.section_detected_by) - detectors
        if unknown:
            raise ValueError(f"{mid} is detected by unknown detectors {sorted(unknown)}")
    for q in catalog.questions:
        for o in q.options:
            missing = set(o.effects.tracks) - known
            if missing:
                raise ValueError(f"{q.id}:{o.id} names unknown directions {sorted(missing)}")
            unknown = set(o.detected_by) - detectors
            if unknown:
                raise ValueError(f"{q.id}:{o.id} is detected by unknown detectors {sorted(unknown)}")
            unknown = set(_stages_named(o)) - stages
            if unknown:
                raise ValueError(f"{q.id}:{o.id} names unknown stages {sorted(unknown)}")
    return catalog


# ---------------------------------------------------------------- answers

def picked_ids(answer: Optional[Dict[str, Any]]) -> List[str]:
    """Option IDs of a normalized answer: ``{"option": id}`` or, for several, ``{"options": [ids]}``."""
    if not answer:
        return []
    if "option" in answer:
        return [answer["option"]]
    return list(answer.get("options") or [])


def level(q: Question, answer: Dict[str, Any], option_id: str) -> str:
    """What an option is in its answer: the base, on a par with it, only some elements, or just on."""
    if q.mix is None:
        return "on"
    if picked_ids(answer)[:1] == [option_id]:
        return "base"
    return "some" if option_id in answer.get("some", ()) else "equal"


def shaped(q: Question, picked: List[str], some: Iterable[str] = (), off: Optional[Iterable[str]] = None
           ) -> Optional[Dict[str, Any]]:
    """An answer in its stored shape. ``off``: facts the owner unticked; None — the answer has no such list."""
    order = [o.id for o in q.options]
    picked = list(dict.fromkeys(picked)) if q.mix else [i for i in order if i in set(picked)]
    if not q.several:
        picked = picked[:1]
    if q.layered and off is not None:
        return {"options": picked, "not": [i for i in order if i in set(off) - set(picked)]}
    if not picked:
        return None
    if len(picked) == 1:
        return {"option": picked[0]}
    some = [i for i in picked[1:] if i in set(some)] if q.mix == "blend" else []
    return {"options": picked, **({"some": some} if some else {})}


def _choice(q: Question, raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """An option answer in its stored shape, or None. Old single answers of a multi question still load."""
    if isinstance(raw.get("options"), list):
        given = raw["options"]
    elif isinstance(raw.get("option"), str):
        given = [raw["option"]]
    else:
        return None
    known = {o.id for o in q.options}

    def valid(items: Any) -> bool:
        return isinstance(items, list) and all(isinstance(i, str) and i in known for i in items)

    if not valid(given) or (len(set(given)) > 1 and not q.several):
        return None
    some, off = raw.get("some"), raw.get("not")
    return shaped(q, given, some if valid(some) else (), off if valid(off) else None)


def chosen_of(answers: Dict[str, Dict[str, Any]]) -> Dict[str, set]:
    return {k: set(picked_ids(v)) for k, v in answers.items() if picked_ids(v)}


def is_open(q: Question, chosen: Dict[str, set]) -> bool:
    return all(set(chosen.get(parent, ())) & set(options) for parent, options in q.when.items())


def normalize(questions: List[Question], answers: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Only valid answers of known questions. Whether their branch is open is decided on the page, where
    the phrase and the files may keep it open too."""
    by_id = {q.id: q for q in questions}
    clean: Dict[str, Dict[str, Any]] = {}
    for qid, raw in (answers or {}).items():
        q = by_id.get(qid)
        if q is None or not isinstance(raw, dict):
            continue
        choice = _choice(q, raw)
        if choice is not None:
            clean[qid] = choice
        elif isinstance(raw.get("own"), str) and raw["own"].strip():
            clean[qid] = {"own": raw["own"].strip()[:500]}
        elif raw.get(LATER):
            clean[qid] = {LATER: True}
    return clean
