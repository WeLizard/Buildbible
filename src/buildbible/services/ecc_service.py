"""ECC (Everything-as-Code) Services: BM25F deterministic skill ranker and continuous learning synthesizer."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional
from ..core.models import ECCSkill


class ECCSkillRanker:
    """Deterministic skill & capability retrieval without LLM using BM25F and character n-grams.
    Faithful to context-retrieval.js from affaan-m/ECC.
    """

    def __init__(self, k1: float = 1.2, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.field_weights = {
            "name": 3.0,
            "keywords": 2.5,
            "domain": 2.0,
            "description": 1.0,
        }

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        # Lowercase, alphanumeric words, strip punctuation
        words = re.findall(r'\b[a-zA-Z0-9а-яА-ЯёЁ_-]+\b', text.lower())
        return [w for w in words if len(w) > 1]

    @staticmethod
    def _trigrams(text: str) -> set[str]:
        clean = re.sub(r'\s+', ' ', text.lower()).strip()
        if len(clean) < 3:
            return {clean}
        return {clean[i:i+3] for i in range(len(clean) - 2)}

    def rank(self, query: str, skills: List[ECCSkill], top_k: int = 5) -> List[Dict[str, Any]]:
        """Ranks skills against query using BM25F + character n-gram overlap."""
        if not skills or not query.strip():
            return []

        query_tokens = self._tokenize(query)
        query_trigrams = self._trigrams(query)
        if not query_tokens and not query_trigrams:
            return []

        # 1. Compute average field lengths across document collection
        n = len(skills)
        avg_lengths = {}
        for field in self.field_weights:
            total_len = sum(len(self._tokenize(self._get_field(s, field))) for s in skills)
            avg_lengths[field] = max(1.0, total_len / n)

        # 2. Compute IDF for query tokens
        doc_freqs: Dict[str, int] = {}
        for token in query_tokens:
            count = 0
            for s in skills:
                combined_tokens = self._tokenize(" ".join(self._get_field(s, f) for f in self.field_weights))
                if token in combined_tokens:
                    count += 1
            doc_freqs[token] = count

        idfs: Dict[str, float] = {}
        for token, df in doc_freqs.items():
            # Standard BM25 IDF with smoothing
            idfs[token] = math.log(1.0 + (n - df + 0.5) / (df + 0.5))

        # 3. Score each skill
        scored: List[Dict[str, Any]] = []
        for s in skills:
            bm25f_score = 0.0

            # Field-weighted term frequency
            for token in query_tokens:
                idf = idfs.get(token, 0.0)
                weighted_tf = 0.0
                for field, weight in self.field_weights.items():
                    field_text = self._get_field(s, field)
                    f_tokens = self._tokenize(field_text)
                    tf = f_tokens.count(token)
                    f_len = max(1, len(f_tokens))
                    # Normalization
                    norm = 1.0 - self.b + self.b * (f_len / avg_lengths[field])
                    weighted_tf += weight * (tf / norm)

                term_score = idf * (weighted_tf * (self.k1 + 1.0)) / (weighted_tf + self.k1)
                bm25f_score += term_score

            # Sub-string / Trigram bonus for partial matches
            combined_text = f"{s.name} {' '.join(s.keywords)} {s.description}".lower()
            s_trigrams = self._trigrams(combined_text)
            ngram_overlap = len(query_trigrams & s_trigrams) / max(1, len(query_trigrams))

            final_score = bm25f_score * 0.7 + ngram_overlap * 3.0

            if final_score > 0.01:
                scored.append({
                    "skill": s.model_dump(mode="json"),
                    "score": round(final_score, 4),
                    "bm25f_score": round(bm25f_score, 4),
                    "ngram_overlap": round(ngram_overlap, 4)
                })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    @staticmethod
    def _get_field(skill: ECCSkill, field: str) -> str:
        if field == "name":
            return skill.name
        elif field == "keywords":
            return " ".join(skill.keywords)
        elif field == "domain":
            return skill.domain
        elif field == "description":
            return skill.description
        return ""


import hashlib
import shlex
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from ..storage.db import DatabaseManager


class ECCToolSynthesizer:
    """Continuous learning synthesizer that promotes repeated runner commands into reusable tools.
    Faithful to continuous-learning-v2 from affaan-m/ECC & §120-133 of PLAN.md.
    Now supports database persistence, collision-proof tool IDs, and verified test generation (BB-33).
    """

    def __init__(self, db_mgr: Optional[DatabaseManager] = None):
        self.db_mgr = db_mgr
        self.observed_commands: List[Dict[str, Any]] = []

    def record_execution(
        self,
        command: str,
        exit_code: int = 0,
        cwd: Optional[str] = None,
        project_id: Optional[str] = None
    ) -> None:
        """Records an execution event to detect patterns, persisting to DB if available."""
        entry = {
            "command": command.strip(),
            "exit_code": exit_code,
            "cwd": cwd or ".",
            "project_id": project_id
        }
        self.observed_commands.append(entry)

        if self.db_mgr:
            try:
                with self.db_mgr.get_connection() as conn:
                    conn.execute(
                        """
                        INSERT INTO ecc_executions (project_id, command, cwd, exit_code)
                        VALUES (?, ?, ?, ?)
                        """,
                        (project_id, command.strip(), cwd or ".", exit_code)
                    )
                    conn.commit()
            except Exception:
                pass

    def detect_candidates(
        self,
        min_occurrences: int = 2,
        project_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Finds repeated successful commands that qualify as candidate reusable tools.
        Considers working directory and project boundaries (BB-33).
        """
        # Load entries from DB if available, else in-memory
        entries: List[Dict[str, Any]] = []
        if self.db_mgr:
            try:
                with self.db_mgr.get_connection() as conn:
                    if project_id:
                        cur = conn.execute(
                            "SELECT command, cwd, exit_code, project_id FROM ecc_executions WHERE exit_code = 0 AND (project_id = ? OR project_id IS NULL)",
                            (project_id,)
                        )
                    else:
                        cur = conn.execute(
                            "SELECT command, cwd, exit_code, project_id FROM ecc_executions WHERE exit_code = 0"
                        )
                    for r in cur.fetchall():
                        entries.append({
                            "command": r["command"],
                            "cwd": r["cwd"],
                            "exit_code": r["exit_code"],
                            "project_id": r["project_id"]
                        })
            except Exception:
                entries = [e for e in self.observed_commands if e["exit_code"] == 0]
        else:
            entries = [e for e in self.observed_commands if e["exit_code"] == 0]

        if project_id:
            entries = [e for e in entries if e.get("project_id") in (None, project_id)]

        # Group by normalized command + cwd + project_id
        freq: Dict[tuple[str, str, Optional[str]], int] = {}
        for entry in entries:
            cmd = entry["command"]
            clean = re.sub(r'\s+', ' ', cmd).strip()
            cwd = entry.get("cwd") or "."
            p_id = entry.get("project_id")
            key = (clean, cwd, p_id)
            freq[key] = freq.get(key, 0) + 1

        candidates = []
        for (cmd, cwd, p_id), count in freq.items():
            if count >= min_occurrences:
                # Generate stable, collision-free tool ID based on command and context hash
                first_token = cmd.split(" ")[0]
                base_name = re.sub(r'[^a-zA-Z0-9_]', '', first_token).lower() or "cmd"
                cmd_hash = hashlib.sha256(f"{cmd}|{cwd}|{p_id or ''}".encode("utf-8")).hexdigest()[:8]
                tool_id = f"tool_ecc_{base_name}_{cmd_hash}"

                try:
                    cmd_tokens = shlex.split(cmd)
                except Exception:
                    cmd_tokens = cmd.split(" ")

                # Generate factual test verifying return code 0 (BB-33: no fake assert True)
                proposed_test = (
                    "import subprocess\n\n"
                    f"def test_{base_name}_routine():\n"
                    f"    res = subprocess.run({cmd_tokens}, shell=False, cwd={repr(cwd)}, capture_output=True, text=True, timeout=30)\n"
                    f"    assert res.returncode == 0\n"
                )

                candidate = {
                    "tool_id": tool_id,
                    "pattern": cmd,
                    "cwd": cwd,
                    "project_id": p_id,
                    "occurrences": count,
                    "confidence_score": min(0.95, round(0.5 + 0.15 * count, 2)),
                    "proposed_function_name": f"run_{base_name}_routine",
                    "proposed_test": proposed_test
                }
                candidates.append(candidate)

                # Persist tool into ecc_tools table if DB is available
                if self.db_mgr:
                    try:
                        with self.db_mgr.get_connection() as conn:
                            conn.execute(
                                """
                                INSERT INTO ecc_tools (tool_id, project_id, pattern, occurrences, confidence_score, proposed_function_name, proposed_test)
                                VALUES (?, ?, ?, ?, ?, ?, ?)
                                ON CONFLICT(tool_id) DO UPDATE SET
                                    occurrences = excluded.occurrences,
                                    confidence_score = excluded.confidence_score,
                                    updated_at = CURRENT_TIMESTAMP
                                """,
                                (tool_id, p_id, cmd, count, candidate["confidence_score"], candidate["proposed_function_name"], proposed_test)
                            )
                            conn.commit()
                    except Exception:
                        pass

        candidates.sort(key=lambda x: x["occurrences"], reverse=True)
        return candidates
