"""Production paths chosen by a project's intended outcome, not its technology.

Only declarative JSON manifests are loaded. No Python / JS from a track is
executed. A preview never reads or modifies a project checkout.
"""
from __future__ import annotations

import json
import os
import re
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ..signals import validate_signals

IDENTIFIER = r"^[a-z][a-z0-9_]*$"
SCHEMA_VERSION = "bb.track/1"


class StageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    requires: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    evidence_types: list[str] = Field(default_factory=list)
    # Capability requests are free-form needs, not names of installed tools.
    needs: list[str] = Field(default_factory=list)
    accepted_by: str = Field(default="owner", pattern=IDENTIFIER)
    terminal: bool = False
    # Observations for onboarding, not evidence of completion. Kept outside the
    # route plan so updating hints cannot invalidate an owner's saved route.
    # passed_hints: files that suggest the stage was done;
    # weak_hints: files that only suggest the stage's checks exist.
    passed_hints: list[dict[str, Any]] = Field(default_factory=list, max_length=64)
    weak_hints: list[dict[str, Any]] = Field(default_factory=list, max_length=64)
    # The shortest route the stage belongs to: 1 — a trial, 2 — for oneself, 3 — for other people.
    # What to do at the stage, in plain words. Both stay outside the plan, like the hints above.
    from_size: int = Field(default=1, ge=1, le=3)
    todo: list[str] = Field(default_factory=list, max_length=12)
    # Skills an agent reads for the work of this stage (onboarding/skill_base.py). Also outside the plan.
    skills: list[str] = Field(default_factory=list, max_length=8)
    # Words of a task or of a section of the task file that speak of this stage: ``stem*`` or an exact form.
    # Only a guess where a task belongs, until someone says it (onboarding/stage_work.py). Also outside the plan.
    words: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("passed_hints", "weak_hints")
    @classmethod
    def valid_hints(cls, value):
        validate_signals(value)
        return value

    @model_validator(mode="after")
    def unique_fields(self):
        if len(set(self.requires)) != len(self.requires):
            raise ValueError(f"Duplicate dependencies for stage '{self.id}'")
        if any(not need.strip() for need in self.needs):
            raise ValueError(f"Stage '{self.id}' has an empty capability requirement")
        if len({need.casefold().strip() for need in self.needs}) != len(self.needs):
            raise ValueError(f"Duplicate capability requirements for stage '{self.id}'")
        return self


class WorkspacePipelineStageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    description: str = ""


class WorkspaceMaterialRuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    path_globs: list[str] = Field(default_factory=list)
    extensions: list[str] = Field(default_factory=list)
    kinds: list[str] = Field(default_factory=list)
    stage: str = Field(pattern=IDENTIFIER)
    # Speaks only when no other rule of the track took the file.
    fallback: bool = False


class WorkspaceAreaSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    summary: str = ""
    stage_ids: list[str] = Field(default_factory=list)
    material_rules: list[WorkspaceMaterialRuleSpec] = Field(default_factory=list)
    tool_ids: list[str] = Field(default_factory=list)
    recipe_kinds: list[str] = Field(default_factory=list)
    supports_3d_pairing: bool = False


# The conveyor (V-91): what a project of this kind is made of. A thing of a kind goes through the kind's
# steps; the stations of the belt are computed from the states of the steps, so the core knows only
# «thing, kind, step» and the words come from here.
CONVEYOR_STATIONS = ("list", "work", "checks", "review", "product", "published", "release")


class ConveyorPartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    note: str = ""
    # A part that is not made of things but is a station of the belt (the build, the release).
    station: Optional[str] = None

    @field_validator("station")
    @classmethod
    def known_station(cls, value):
        if value is not None and value not in CONVEYOR_STATIONS:
            raise ValueError(f"Unknown conveyor station '{value}'")
        return value


class ConveyorStepSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    # How to look at the thing at this step: where and from which point of view (a product check is made
    # where the thing will live, e.g. from the game camera), shown beside the owner's decision.
    look: str = ""
    # The stage of the route this step belongs to; empty — the stage of the kind.
    stage: Optional[str] = Field(default=None, pattern=IDENTIFIER)


class ConveyorKindSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    part: str = Field(pattern=IDENTIFIER)
    stage: Optional[str] = Field(default=None, pattern=IDENTIFIER)
    steps: list[ConveyorStepSpec] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_steps(self):
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate step IDs in conveyor kind '{self.id}'")
        return self


class ConveyorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = "Из чего состоит проект"
    parts: list[ConveyorPartSpec] = Field(min_length=1)
    kinds: list[ConveyorKindSpec] = Field(min_length=1)
    station_labels: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def consistent(self):
        parts = [p.id for p in self.parts]
        kinds = [k.id for k in self.kinds]
        if len(parts) != len(set(parts)) or len(kinds) != len(set(kinds)):
            raise ValueError("Duplicate part or kind IDs in the conveyor")
        thing_parts = {p.id for p in self.parts if p.station is None}
        for kind in self.kinds:
            if kind.part not in thing_parts:
                raise ValueError(f"Conveyor kind '{kind.id}' refers to unknown part '{kind.part}'")
        unknown = set(self.station_labels) - set(CONVEYOR_STATIONS)
        if unknown:
            raise ValueError(f"Unknown conveyor station label(s) {sorted(unknown)}")
        return self


class TrackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["bb.track/1"]
    id: str = Field(pattern=IDENTIFIER)
    title: str = Field(min_length=1)
    description: str = ""
    intent_tags: list[str] = Field(default_factory=list)
    packs: list[str] = Field(default_factory=list)
    agent_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    # Human names for machine IDs (data, not code). Optional; an ID without a label is shown as is.
    evidence_labels: dict[str, str] = Field(default_factory=dict)
    output_labels: dict[str, str] = Field(default_factory=dict)
    stages: list[StageSpec] = Field(min_length=1)
    workspace_stages: list[WorkspacePipelineStageSpec] = Field(default_factory=list)
    workspace_areas: list[WorkspaceAreaSpec] = Field(default_factory=list)
    conveyor: Optional[ConveyorSpec] = None

    @model_validator(mode="after")
    def validate_graph(self):
        stage_ids = [item.id for item in self.stages]
        if len(stage_ids) != len(set(stage_ids)):
            raise ValueError(f"Duplicate stage IDs in track '{self.id}'")
        allowed = set(stage_ids)
        for item in self.stages:
            unknown = set(item.requires) - allowed
            if unknown:
                raise ValueError(f"Unknown prerequisite(s) {sorted(unknown)} in {self.id}:{item.id}")
        _sort_graph({stage.id: stage.requires for stage in self.stages})

        if not any(stage.terminal for stage in self.stages):
            raise ValueError(
                f"Track '{self.id}' has no terminal stage: mark a final stage with terminal=true"
            )
        for item in self.stages:
            if not item.evidence_types:
                raise ValueError(
                    f"Track '{self.id}', stage '{item.id}' has no evidence_types; "
                    "specify how the result can be verified"
                )
            if item.accepted_by != "owner" and item.accepted_by not in self.agent_roles:
                raise ValueError(
                    f"Track '{self.id}', stage '{item.id}' refers to unknown accepting role "
                    f"'{item.accepted_by}'"
                )
            if item.terminal and any(item.id in next_stage.requires for next_stage in self.stages):
                raise ValueError(
                    f"Track '{self.id}', terminal stage '{item.id}' cannot have successors"
                )
        for field, used in (("evidence_labels", {e for st in self.stages for e in st.evidence_types}),
                            ("output_labels", {o for st in self.stages for o in st.outputs})):
            labels = getattr(self, field)
            unknown = set(labels) - used
            if unknown:
                raise ValueError(f"Track '{self.id}' {field} name unknown ID(s) {sorted(unknown)}: "
                                 "labels must refer to IDs used by its stages")
            if any(not v.strip() for v in labels.values()):
                raise ValueError(f"Track '{self.id}' {field} has an empty label")
        for kind in self.conveyor.kinds if self.conveyor else []:
            named = {kind.stage, *(step.stage for step in kind.steps)} - {None}
            if unknown := named - allowed:
                raise ValueError(f"Conveyor kind '{kind.id}' refers to unknown stage(s) {sorted(unknown)}")

        ws_stage_ids = [item.id for item in self.workspace_stages]
        if len(ws_stage_ids) != len(set(ws_stage_ids)):
            raise ValueError(f"Duplicate workspace stage IDs in track '{self.id}'")
        ws_area_ids = [item.id for item in self.workspace_areas]
        if len(ws_area_ids) != len(set(ws_area_ids)):
            raise ValueError(f"Duplicate workspace area IDs in track '{self.id}'")
        allowed_ws_stages = set(ws_stage_ids)
        for area in self.workspace_areas:
            for rule in area.material_rules:
                if rule.stage not in allowed_ws_stages:
                    raise ValueError(
                        f"Workspace area '{area.id}' references unknown pipeline stage '{rule.stage}'"
                    )
        return self


class AddedStage(BaseModel):
    """A stage put into a route besides those of its tracks: asked for by an answer or by the owner.

    ``after`` — the stage it follows; what followed that stage follows this one now. ``before`` with
    ``joins`` — it gathers the ends of the joined tracks and stands right before the named stage.
    Without either, or when the stage it follows is not in the route, it comes last, before the closing stage."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$")
    title: str = Field(min_length=1, max_length=120)
    after: Optional[str] = None
    before: Optional[str] = None
    joins: list[str] = Field(default_factory=list)
    evidence_types: list[str] = Field(default_factory=lambda: ["owner_decision"], min_length=1)


SIZES = (1, 2, 3)
FULL = 3


class TrackLink(BaseModel):
    """An explicit cross-track dependency: 'to_stage' needs 'from_stage'."""
    model_config = ConfigDict(extra="forbid", strict=True)
    from_stage: str = Field(min_length=3)
    to_stage: str = Field(min_length=3)


def _sort_graph(dependencies: dict[str, list[str]]) -> list[str]:
    """Stable topological order or ValueError for a missing node or a cycle."""
    visiting: set[str] = set()
    visited: set[str] = set()
    result: list[str] = []

    def visit(node: str) -> None:
        if node not in dependencies:
            raise ValueError(f"Unknown stage '{node}'")
        if node in visiting:
            raise ValueError(f"Cycle in production stages, near '{node}'")
        if node in visited:
            return
        visiting.add(node)
        for predecessor in dependencies[node]:
            visit(predecessor)
        visiting.remove(node)
        visited.add(node)
        result.append(node)

    for key in dependencies:
        visit(key)
    return result


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _reshape(nodes: dict[str, dict[str, Any]], gone: set[str], cut: set[str],
             added: list[AddedStage], selected: list[TrackSpec]) -> dict[str, dict[str, Any]]:
    """The graph with some stages taken out and others put in. Final stages are found anew: whatever
    nothing follows any more ends the route."""
    labels: dict[str, str] = {}
    for item in reversed(selected):  # the first track's words win
        labels.update(item.evidence_labels)
    base = selected[0].id
    closing = {key for key, node in nodes.items() if node["terminal"]}

    def put(stage: AddedStage, requires: list[str]) -> None:
        if stage.id in nodes:
            raise ValueError(f"Stage '{stage.id}' is already in the route")
        nodes[stage.id] = {
            "id": stage.id, "track_id": base, "title": stage.title, "requires": requires, "outputs": [],
            "evidence_types": list(stage.evidence_types),
            "evidence_labels": {k: labels[k] for k in stage.evidence_types if k in labels},
            "output_labels": {}, "needs": [], "accepted_by": "owner", "terminal": False}

    def ends(track: str) -> list[str]:
        """What a track has at the end without its closing stage."""
        mine = {k for k, n in nodes.items() if n["track_id"] == track and k not in closing}
        followed = {r for k in mine for r in nodes[k]["requires"]}
        return [k for k in nodes if k in mine and k not in followed]

    late, tail = [], {}  # tail: stages added after the same one keep the order they were given in
    for stage in added:
        if stage.id in cut:
            continue
        if stage.before in nodes:
            parts = [key for track in stage.joins for key in ends(track)]
            for key, node in nodes.items():
                if node["track_id"] in stage.joins:
                    if key in closing:  # a part that joins the whole does not end the project by itself
                        gone.add(key)
                    if not node["requires"] and stage.after in nodes:
                        node["requires"] = [stage.after]
            put(stage, _unique([*nodes[stage.before]["requires"], *parts]))
            nodes[stage.before]["requires"] = [stage.id]
        elif stage.before is None and stage.after in nodes:
            anchor = tail.get(stage.after, stage.after)
            for node in nodes.values():
                node["requires"] = [stage.id if r == anchor else r for r in node["requires"]]
            put(stage, [anchor])
            tail[stage.after] = stage.id
        else:
            late.append(stage)

    for key in [k for k in nodes if k in gone]:
        before = nodes.pop(key)["requires"]
        for node in nodes.values():
            if key in node["requires"]:
                at = node["requires"].index(key)
                node["requires"] = _unique([*node["requires"][:at], *before, *node["requires"][at + 1:]])
    if not nodes:
        raise ValueError("В маршруте должен остаться хотя бы один этап")

    for stage in late:  # the owner's own stage: the last thing before the closing one
        final = next((k for k in nodes if k in closing and nodes[k]["track_id"] == base), None)
        if final is not None:
            put(stage, list(nodes[final]["requires"]))
            nodes[final]["requires"] = [stage.id]
        else:
            put(stage, ends(base) or ends(next(iter(nodes.values()))["track_id"]))

    needed = {r for node in nodes.values() for r in node["requires"]}
    for key, node in nodes.items():
        node["terminal"] = key not in needed
    return nodes


class ProductionTracks:
    """Strict JSON track registry; plans are preview-only until owner adoption."""

    def __init__(self, catalog_dir: Optional[Path] = None):
        self._tracks: dict[str, TrackSpec] = {}
        # Bundled tracks are examples, not a fixed enum of allowed domains.
        self._load_catalog(resources.files("buildbible.tracks").joinpath("catalog"))

        # The optional external catalog is additive and explicitly configured.
        # Never discover executable plugins or read a project's files as code.
        user_catalog = catalog_dir if catalog_dir is not None else os.environ.get("BUILDBIBLE_TRACKS_DIR")
        if user_catalog is not None:
            directory = Path(user_catalog).expanduser().resolve()
            if not directory.is_dir():
                raise ValueError(f"Production tracks directory does not exist: {directory}")
            self._load_catalog(directory, external=True)

    def _load_catalog(self, directory, *, external: bool = False) -> None:
        for item in sorted(directory.iterdir(), key=lambda entry: entry.name):
            if not item.name.endswith(".json"):
                continue
            if external and item.is_symlink():
                raise ValueError(f"Symlinked production manifest is not allowed: {item.name}")
            if not item.is_file():
                continue
            try:
                with item.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                manifest = TrackSpec.model_validate(payload)
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"Cannot read track manifest '{item.name}': {exc}") from exc
            except ValidationError as exc:
                issue = exc.errors()[0]
                # User-facing error names the manifest and the first actionable
                # field/rule, instead of dumping a Pydantic traceback.
                reason = str(issue["msg"]).removeprefix("Value error, ")
                raise ValueError(
                    f"Invalid track manifest '{item.name}': {reason}"
                ) from exc
            if manifest.id in self._tracks:
                raise ValueError(f"Duplicate production track '{manifest.id}'")
            self._tracks[manifest.id] = manifest

    def stage_hints(self, qualified_id: str) -> dict[str, list[dict[str, Any]]]:
        """File-signal hints of a stage ``track:stage``: observations, never a verdict."""
        track_id, _, stage_id = qualified_id.partition(":")
        track = self._tracks.get(track_id)
        stage = next((s for s in track.stages if s.id == stage_id), None) if track else None
        if stage is None:
            return {"passed": [], "weak": []}
        return {"passed": list(stage.passed_hints), "weak": list(stage.weak_hints)}

    def stage_todo(self, qualified_id: str) -> list[str]:
        """What to do at a stage ``track:stage``, in plain words; empty when the track does not say."""
        track_id, _, stage_id = qualified_id.partition(":")
        track = self._tracks.get(track_id)
        stage = next((s for s in track.stages if s.id == stage_id), None) if track else None
        return list(stage.todo) if stage else []

    def stage_skills(self, qualified_id: str) -> list[str]:
        """Skills that help with a stage ``track:stage``; the skills of the whole track stand for all its stages."""
        track_id, _, stage_id = qualified_id.partition(":")
        track = self._tracks.get(track_id)
        stage = next((s for s in track.stages if s.id == stage_id), None) if track else None
        return list(dict.fromkeys([*stage.skills, *track.skills])) if stage else []

    def stage_words(self, qualified_id: str) -> list[str]:
        """Words that speak of a stage ``track:stage``: a guess, never a decision."""
        track_id, _, stage_id = qualified_id.partition(":")
        track = self._tracks.get(track_id)
        stage = next((s for s in track.stages if s.id == stage_id), None) if track else None
        return list(stage.words) if stage else []

    def stage_ids(self, track_id: str) -> list[str]:
        """Every stage of a track in its order, as ``track:stage``: a short route leaves some of them out."""
        track = self._tracks.get(track_id)
        return [f"{track_id}:{s.id}" for s in track.stages] if track else []

    def workspace_spec(self, track_id: str) -> Optional[dict[str, Any]]:
        """Return track-defined workspace stages and areas, if the pack provides them."""
        track = self._tracks.get(track_id)
        if track is None or not track.workspace_areas:
            return None
        return {
            "track_id": track.id,
            "track_title": track.title,
            "stages": [item.model_dump() for item in track.workspace_stages],
            "areas": [item.model_dump() for item in track.workspace_areas],
        }

    def conveyor_spec(self, track_id: str) -> Optional[dict[str, Any]]:
        """What a project of this track is made of: parts, kinds of things and their steps; None when
        the track does not say."""
        track = self._tracks.get(track_id)
        if track is None or track.conveyor is None:
            return None
        spec = track.conveyor.model_dump()
        for kind in spec["kinds"]:
            # Every step names its stage the way the route does: ``track:stage``.
            own = kind.pop("stage")
            for step in kind["steps"]:
                stage = step["stage"] or own
                step["stage"] = f"{track.id}:{stage}" if stage else None
        return {"track_id": track.id, "track_title": track.title, **spec}

    def list_tracks(self) -> list[dict[str, Any]]:
        return [
            {
                "id": item.id,
                "title": item.title,
                "description": item.description,
                "intent_tags": item.intent_tags,
                "packs": item.packs,
                "stage_count": len(item.stages),
            }
            for item in self._tracks.values()
        ]

    def suggest(self, goal: str) -> list[dict[str, Any]]:
        """Non-binding hints from an EXPLICIT author goal, never from file names.

        False negatives are safer than silently assigning production machinery
        from technologies seen in the repository. No track is auto-selected.
        """
        words = set(re.findall(r"[a-zа-яё0-9]+", goal.casefold()))
        choices = []
        for item in self._tracks.values():
            hits = [
                tag for tag in item.intent_tags
                if tag.casefold() in words or (
                    len(tag) >= 5
                    and any(word.startswith(tag.casefold()) for word in words)
                )
            ]
            if hits:
                choices.append({
                    "track_id": item.id,
                    "matched_intent_tags": _unique(hits),
                    "score": len(hits),
                    "requires_confirmation": True,
                })
        return sorted(choices, key=lambda choice: (-choice["score"], choice["track_id"]))

    def preview(
        self,
        goal: str,
        track_ids: list[str],
        links: Optional[list[TrackLink]] = None,
        *,
        sizes: Optional[dict[str, int]] = None,
        cut: Iterable[str] = (),
        added: Iterable[AddedStage] = (),
        titles: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        """Assemble namespaced DAGs without mutating a source repository.

        A movie-making stage and a game-making stage are independent unless an
        explicit link connects them. Their separate acceptance/evidence gates
        remain in the merged plan.

        ``sizes`` (track -> 1, 2 or 3) leaves out the stages a shorter route does not need, ``cut`` names
        stages to leave out, ``added`` puts stages in and ``titles`` renames some. A stage that goes hands
        its prerequisites to what followed it, and the IDs of the rest stay, so accepted work stays too.
        """
        if not goal.strip():
            raise ValueError("The author must provide an explicit production goal")
        if not track_ids or len(set(track_ids)) != len(track_ids):
            raise ValueError("Select at least one distinct production track")

        try:
            selected = [self._tracks[track_id] for track_id in track_ids]
        except KeyError as exc:
            raise ValueError(f"Unknown production track '{exc.args[0]}'") from exc

        nodes: dict[str, dict[str, Any]] = {}
        for item in selected:
            for stage in item.stages:
                qualified = f"{item.id}:{stage.id}"
                nodes[qualified] = {
                    "id": qualified,
                    "track_id": item.id,
                    "title": stage.title,
                    "requires": [f"{item.id}:{prior}" for prior in stage.requires],
                    "outputs": list(stage.outputs),
                    "evidence_types": list(stage.evidence_types),
                    "evidence_labels": {k: item.evidence_labels[k] for k in stage.evidence_types
                                        if k in item.evidence_labels},
                    "output_labels": {k: item.output_labels[k] for k in stage.outputs
                                      if k in item.output_labels},
                    "needs": list(stage.needs),
                    "accepted_by": stage.accepted_by,
                    "terminal": stage.terminal,
                }

        normalized_links = []
        for link in links or []:
            if link.from_stage not in nodes or link.to_stage not in nodes:
                raise ValueError(
                    f"Cross-track link refers to unknown stage "
                    f"'{link.from_stage}' or '{link.to_stage}'"
                )
            if link.from_stage not in nodes[link.to_stage]["requires"]:
                nodes[link.to_stage]["requires"].append(link.from_stage)
            normalized_links.append(link.model_dump())

        for key, title in (titles or {}).items():
            if key in nodes and title.strip():
                nodes[key]["title"] = title.strip()
        gone = {f"{item.id}:{stage.id}" for item in selected for stage in item.stages
                if stage.from_size > (sizes or {}).get(item.id, FULL)}
        gone |= {key for key in cut if key in nodes}
        added = list(added)
        if gone or added:
            nodes = _reshape(nodes, gone, set(cut), added, selected)

        ordered = _sort_graph({key: node["requires"] for key, node in nodes.items()})
        return {
            "schema_version": "bb.track_plan/1",
            "goal": goal.strip(),
            "track_ids": [item.id for item in selected],
            "packs": _unique([pack for item in selected for pack in item.packs]),
            "agent_roles": _unique([role for item in selected for role in item.agent_roles]),
            "skills": _unique([skill for item in selected for skill in item.skills]),
            "stages": [nodes[key] for key in ordered],
            "terminal_stage_ids": [key for key in ordered if nodes[key]["terminal"]],
            "links": normalized_links,
            "status": "preview",
            "owner_approved": False,
            "project_files_changed": False,
        }
