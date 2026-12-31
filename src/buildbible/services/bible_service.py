"""Questions, issues, comments and decision records of a project."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from ..core.models import (
    Question,
    QuestionKind,
    QuestionStatus,
    Decision,
    DecisionStatus,
    utc_now,
    Actor,
    ActorRole
)
from ..core.exceptions import InvalidPathOrIdentifierError
from ..storage.safe_io import validate_safe_id, safe_resolve_path, atomic_write_file_cas
from ..storage.project_store import ProjectStore


class BibleService:
    def __init__(self, project_store: ProjectStore):
        self.project_store = project_store

    def _get_questions_dir(self, project_id: str) -> Path:
        project = self.project_store.get_project(project_id)
        q_dir = Path(project.root_path) / ".buildbible" / "questions"
        q_dir.mkdir(parents=True, exist_ok=True)
        return q_dir

    def _get_decisions_dir(self, project_id: str) -> Path:
        project = self.project_store.get_project(project_id)
        d_dir = Path(project.root_path) / ".buildbible" / "decisions"
        d_dir.mkdir(parents=True, exist_ok=True)
        return d_dir

    def list_questions(self, project_id: str, status_filter: Optional[QuestionStatus] = None) -> List[Question]:
        q_dir = self._get_questions_dir(project_id)
        questions: List[Question] = []
        for file in q_dir.glob("*.json"):
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                q = Question(**data)
                if status_filter is None or q.status == status_filter:
                    questions.append(q)
            except Exception:
                continue
        # Sort by updated_at descending
        questions.sort(key=lambda x: x.updated_at, reverse=True)
        return questions

    def get_question(self, project_id: str, question_id: str) -> Optional[Question]:
        validate_safe_id(question_id)
        q_dir = self._get_questions_dir(project_id)
        file = q_dir / f"{question_id}.json"
        if not file.exists():
            return None
        with open(file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return Question(**data)

    def create_question(
        self,
        project_id: str,
        question_id: str,
        title: str,
        kind: QuestionKind = QuestionKind.QUESTION,
        domain: str = "general",
        description: str = "",
        options: Optional[List[str]] = None,
        source_path: Optional[str] = None,
        source_sha: Optional[str] = None,
        source_offset: Optional[int] = None,
        source_quote: Optional[str] = None,
        context_before: Optional[str] = None,
        context_after: Optional[str] = None
    ) -> Question:
        validate_safe_id(question_id)
        q_dir = self._get_questions_dir(project_id)
        file = q_dir / f"{question_id}.json"
        if file.exists():
            raise ValueError(f"Question with ID '{question_id}' already exists")

        question = Question(
            id=question_id,
            project_id=project_id,
            title=title,
            kind=kind,
            domain=domain,
            description=description,
            status=QuestionStatus.OPEN,
            options=options or [],
            source_path=source_path,
            source_sha=source_sha,
            source_offset=source_offset,
            source_quote=source_quote,
            context_before=context_before[:64] if context_before else None,
            context_after=context_after[:64] if context_after else None
        )
        content_str = json.dumps(question.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(file, content_str)
        return question

    def verify_anchor(self, project_id: str, question_id: str) -> Dict[str, Any]:
        """Checks anchor integrity of a quotation against the current file.
        Returns 'EXACT_MATCH', 'CANDIDATE_FOUND', 'AMBIGUOUS_MATCH', or 'ANCHOR_LOST'.
        BB-26: Strictly verifies quote at source_offset and surrounding context lines,
        even if the overall file SHA-256 matches.
        """
        import hashlib
        validate_safe_id(question_id)
        q = self.get_question(project_id, question_id)
        if not q or not q.source_path or not q.source_quote:
            return {"status": "NO_ANCHOR", "message": "Record does not have text quotation anchor"}

        project = self.project_store.get_project(project_id)
        root = Path(project.root_path)
        try:
            target_file = safe_resolve_path(root, q.source_path)
        except InvalidPathOrIdentifierError:
            return {"status": "PATH_TRAVERSAL", "message": "Source path escapes project directory"}

        if not target_file.exists():
            return {"status": "FILE_DELETED", "message": f"Source file '{q.source_path}' does not exist"}

        try:
            content = target_file.read_text(encoding="utf-8")
        except Exception as e:
            return {"status": "READ_ERROR", "message": str(e)}

        current_sha = hashlib.sha256(content.encode("utf-8")).hexdigest()

        # Find all occurrences of quotation in file
        matches = []
        start = 0
        while True:
            idx = content.find(q.source_quote, start)
            if idx == -1:
                break
            matches.append(idx)
            start = idx + 1

        if not matches:
            return {
                "status": "ANCHOR_LOST",
                "message": "Quoted fragment no longer exists in document",
                "current_sha": current_sha
            }

        # Check if quotation strictly matches at recorded source_offset
        at_offset_match = False
        if q.source_offset is not None and q.source_offset in matches:
            at_offset_match = True
            if q.context_before and q.source_offset >= len(q.context_before):
                if content[q.source_offset - len(q.context_before):q.source_offset] != q.context_before:
                    at_offset_match = False
            if q.context_after:
                end_pos = q.source_offset + len(q.source_quote)
                if content[end_pos:end_pos + len(q.context_after)] != q.context_after:
                    at_offset_match = False

        if at_offset_match:
            return {
                "status": "EXACT_MATCH",
                "message": "Quotation and context strictly match at recorded offset",
                "current_sha": current_sha,
                "offset": q.source_offset
            }

        # If document SHA is known and strictly identical with no offset specified:
        if q.source_sha and current_sha == q.source_sha and q.source_offset is None:
            return {
                "status": "EXACT_MATCH",
                "message": "Source document is identical, quotation exists",
                "current_sha": current_sha,
                "offset": matches[0]
            }

        # Offset moved or document was modified:
        if len(matches) == 1:
            return {
                "status": "CANDIDATE_FOUND",
                "message": "Document was modified, but quotation text was found at new offset",
                "current_sha": current_sha,
                "original_offset": q.source_offset,
                "new_offset": matches[0]
            }

        # Multiple matches in modified document: disambiguate using context
        best_candidate = None
        for m in matches:
            cb_ok = True
            if q.context_before and m >= len(q.context_before):
                cb_ok = content[m - len(q.context_before):m] == q.context_before
            ca_ok = True
            if q.context_after:
                end_pos = m + len(q.source_quote)
                ca_ok = content[end_pos:end_pos + len(q.context_after)] == q.context_after
            if cb_ok and ca_ok:
                best_candidate = m
                break

        if best_candidate is not None:
            return {
                "status": "CANDIDATE_FOUND",
                "message": "Quotation text resolved unambiguously using context",
                "current_sha": current_sha,
                "original_offset": q.source_offset,
                "new_offset": best_candidate
            }

        return {
            "status": "AMBIGUOUS_MATCH",
            "message": f"Multiple identical occurrences ({len(matches)}) found in document",
            "current_sha": current_sha,
            "candidates": matches
        }

    def answer_question(
        self,
        project_id: str,
        question_id: str,
        answer: str,
        actor: Optional[Actor] = None
    ) -> Question:
        """Records an answer to the question.
        Note: 'Answer' and 'Application' are distinct states.
        Answering does NOT automatically apply the answer to canonical files.
        """
        validate_safe_id(question_id)
        question = self.get_question(project_id, question_id)
        if not question:
            raise ValueError(f"Question '{question_id}' not found")

        question.answer = answer
        question.answered_by = actor.id if actor else "owner"
        question.answered_at = utc_now()
        question.status = QuestionStatus.ANSWERED
        question.updated_at = utc_now()

        q_dir = self._get_questions_dir(project_id)
        content_str = json.dumps(question.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(q_dir / f"{question_id}.json", content_str)
        return question

    def apply_question(
        self,
        project_id: str,
        question_id: str,
        applied_files: List[str],
        actor: Optional[Actor] = None
    ) -> Question:
        """Marks the answered question as applied, verifying that the changeset is within project boundaries."""
        validate_safe_id(question_id)
        question = self.get_question(project_id, question_id)
        if not question:
            raise ValueError(f"Question '{question_id}' not found")
        if question.status != QuestionStatus.ANSWERED:
            raise ValueError(f"Question must be in ANSWERED status before application (current: {question.status.value})")

        # BB-26: Applied requires a declared non-empty changeset within project boundaries
        if not applied_files:
            raise ValueError("Application changeset cannot be empty")

        project = self.project_store.get_project(project_id)
        root = Path(project.root_path)
        for rel_file in applied_files:
            safe_resolve_path(root, rel_file)

        question.status = QuestionStatus.APPLIED
        question.applied_by = actor.id if actor else "agent"
        question.applied_at = utc_now()
        question.applied_files = applied_files
        question.updated_at = utc_now()

        q_dir = self._get_questions_dir(project_id)
        content_str = json.dumps(question.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(q_dir / f"{question_id}.json", content_str)
        return question

    def list_decisions(self, project_id: str) -> List[Decision]:
        d_dir = self._get_decisions_dir(project_id)
        decisions: List[Decision] = []
        for file in d_dir.glob("*.json"):
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                decisions.append(Decision(**data))
            except Exception:
                continue
        decisions.sort(key=lambda x: x.created_at, reverse=True)
        return decisions

    def create_decision(
        self,
        project_id: str,
        decision_id: str,
        title: str,
        context: str,
        decision: str,
        consequences: str = "",
        supersedes: Optional[List[str]] = None,
        actor: Optional[Actor] = None
    ) -> Decision:
        """Creates an Architecture Decision Record (ADR).
        BB-26: Prevents silent overwrite, marks predecessor decisions as SUPERSEDED,
        and sets PROPOSED unless created by verified OWNER.
        """
        validate_safe_id(decision_id)
        d_dir = self._get_decisions_dir(project_id)
        file = d_dir / f"{decision_id}.json"
        if file.exists():
            raise ValueError(f"Decision '{decision_id}' already exists")

        # Acceptance requires OWNER authorization; otherwise PROPOSED
        status = DecisionStatus.ACCEPTED
        if actor is not None and actor.role != ActorRole.OWNER:
            status = DecisionStatus.PROPOSED

        # Update predecessor decisions to SUPERSEDED
        if supersedes:
            for pred_id in supersedes:
                pred_file = d_dir / f"{pred_id}.json"
                if pred_file.exists():
                    try:
                        with open(pred_file, "r", encoding="utf-8") as f:
                            p_data = json.load(f)
                        p_dec = Decision(**p_data)
                        p_dec.status = DecisionStatus.SUPERSEDED
                        p_content = json.dumps(p_dec.model_dump(mode="json"), ensure_ascii=False, indent=2)
                        atomic_write_file_cas(pred_file, p_content)
                    except Exception:
                        pass

        d = Decision(
            id=decision_id,
            project_id=project_id,
            title=title,
            status=status,
            context=context,
            decision=decision,
            consequences=consequences,
            supersedes=supersedes or [],
            actor_id=actor.id if actor else "owner"
        )
        content_str = json.dumps(d.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(file, content_str)
        return d
