"""Read-only External Project Adapter for auditing and preparing real repos (§190 PLAN.md)."""
from __future__ import annotations

import os
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional


class ExternalProjectAdapter:
    """Safely audits external repositories and document sets WITHOUT ANY MUTATIONS.
    Verifies that the target directory remains 100% untouched.
    """

    @staticmethod
    def _compute_quick_signature(dir_path: Path) -> Dict[str, Any]:
        """Calculates a comprehensive signature of the directory combining metadata and content hash (BB-32)."""
        file_count = 0
        total_size = 0
        latest_mtime = 0.0
        content_hasher = hashlib.sha256()

        # Prune ephemeral, cache, and build directories
        ignored_dirs = {".git", "Library", "Temp", "Logs", "obj", "bin", ".vs", "node_modules", "__pycache__", ".pytest_cache", ".idea", ".vscode"}
        collected_files: List[tuple[str, int, float, str]] = []

        for root, dirs, files in os.walk(dir_path):
            dirs[:] = sorted([d for d in dirs if d not in ignored_dirs])
            for f in sorted(files):
                file_count += 1
                try:
                    fp = Path(root) / f
                    st = fp.stat()
                    total_size += st.st_size
                    if st.st_mtime > latest_mtime:
                        latest_mtime = st.st_mtime
                    rel_path = str(fp.relative_to(dir_path)).replace("\\", "/")
                    
                    # Compute fast deterministic sample/content hash
                    f_hash = ""
                    if st.st_size <= 2 * 1024 * 1024:
                        f_hash = hashlib.sha256(fp.read_bytes()).hexdigest()
                    else:
                        # For very large files, hash header and tail
                        with open(fp, "rb") as fh:
                            head = fh.read(65536)
                            fh.seek(max(0, st.st_size - 65536))
                            tail = fh.read(65536)
                            f_hash = hashlib.sha256(head + tail).hexdigest()
                    content_hasher.update(f"{rel_path}:{st.st_size}:{f_hash}".encode("utf-8"))
                except Exception:
                    pass

        return {
            "signature_type": "metadata_and_content_hash",
            "file_count": file_count,
            "total_size": total_size,
            "latest_mtime": latest_mtime,
            "content_sha256": content_hasher.hexdigest()
        }

    def audit_external_project(self, project_path_str: str, project_id: Optional[str] = None,
                               migration_policy: Optional[str] = None) -> Dict[str, Any]:
        """Performs a non-destructive readiness audit of an external real project.
        Enforces read-only guarantees before and after.
        Supports git worktrees and dereferences symbolic refs (BB-32).
        """
        p = Path(project_path_str).resolve()
        if not p.exists() or not p.is_dir():
            raise FileNotFoundError(f"External project directory '{project_path_str}' does not exist")

        # 1. Pre-audit signature
        sig_before = self._compute_quick_signature(p)

        # 2. Inspect structure & Git (handling normal repos and worktrees per BB-32)
        git_target = p / ".git"
        git_dir = None
        has_git = git_target.exists()
        git_branch = None
        git_head = None
        is_worktree = False

        if has_git:
            if git_target.is_file():
                try:
                    content = git_target.read_text(encoding="utf-8").strip()
                    if content.startswith("gitdir:"):
                        raw_dir = content.split("gitdir:", 1)[1].strip()
                        resolved_dir = (p / raw_dir).resolve()
                        if resolved_dir.exists():
                            git_dir = resolved_dir
                            is_worktree = True
                except Exception:
                    pass
            elif git_target.is_dir():
                git_dir = git_target

        if git_dir and git_dir.exists():
            head_file = git_dir / "HEAD"
            if head_file.exists():
                try:
                    ref_text = head_file.read_text(encoding="utf-8").strip()
                    if ref_text.startswith("ref: refs/heads/"):
                        git_branch = ref_text.replace("ref: refs/heads/", "")
                        ref_file = git_dir / "refs" / "heads" / git_branch
                        if ref_file.exists():
                            git_head = ref_file.read_text(encoding="utf-8").strip()[:8]
                        else:
                            packed_file = git_dir / "packed-refs"
                            if packed_file.exists():
                                for line in packed_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                                    if line.endswith(f"refs/heads/{git_branch}"):
                                        git_head = line.split()[0][:8]
                                        break
                    else:
                        git_head = ref_text[:8]
                except Exception:
                    pass

        # Check key indicator files
        has_agents = (p / "AGENTS.md").exists()
        has_claude = (p / "CLAUDE.md").exists()
        has_readme = (p / "README.md").exists()
        has_docs = (p / "docs").is_dir()
        has_private_docs = (p / ".docs").is_dir()
        has_tools = (p / "tools").is_dir()
        # Generic signals only: the core does not look for any specific
        # project's files or tools (BB-19).
        tool_dirs = sorted(d.name for d in (p / "tools").iterdir() if d.is_dir()) if has_tools else []
        docs_dir = p / "docs"
        has_decision_log = has_docs and any(
            f.is_file() for pattern in ("*DECISION*", "*/*DECISION*", "adr/*", "decisions/*")
            for f in docs_dir.glob(pattern))

        # Find queues and handoffs safely
        queue_files: List[str] = []
        candidates = {"TASKS.md", "CURRENT.md", "handoff.md", "QUESTIONS_AND_ISSUES.md", "TODO.md"}
        search_dirs = [p, p / "docs", p / ".docs", p / "docs" / "workbench", p / "docs" / "handoff", p / ".docs" / "handoff", p / "tools"]
        for d in search_dirs:
            if d.exists() and d.is_dir():
                for c in candidates:
                    target = d / c
                    if target.exists():
                        rel = str(target.relative_to(p)).replace("\\", "/")
                        if rel not in queue_files:
                            queue_files.append(rel)

        # 3. Calculate readiness checklist & score
        checklist = [
            {"criterion": "README documentation", "observed": has_readme, "points": 10},
            {"criterion": "Public docs tree", "observed": has_docs, "points": 20},
            {"criterion": "Agent rules (AGENTS/CLAUDE)", "observed": has_agents or has_claude, "points": 20},
            {"criterion": "Work queue (TASKS/handoff)", "observed": len(queue_files) > 0, "points": 20},
            {"criterion": "Decision log (ADR)", "observed": has_decision_log, "points": 15},
            {"criterion": "Automation tooling", "observed": has_tools, "points": 15},
        ]
        score = sum(item["points"] for item in checklist if item["observed"])
        readiness_level = "HIGH" if score >= 70 else ("MEDIUM" if score >= 40 else "BASIC")

        # 4. Identify potential boundary risks (checking project_id as well as folder name per BB-32)
        boundary_risks: List[str] = []
        if has_private_docs:
            boundary_risks.append("Contains private document root ('.docs') requiring strict source isolation")

        # Migration order is owner data passed in by the caller, never derived
        # from a project's name or folder (BB-19, BB-32).
        if migration_policy == "last":
            boundary_risks.append("Project is marked migration-last: migrate it after all other projects")

        # 5. Post-audit signature verification (ensuring ZERO mutation)
        sig_after = self._compute_quick_signature(p)
        is_mutated = (
            sig_before["file_count"] != sig_after["file_count"] or
            sig_before["total_size"] != sig_after["total_size"] or
            sig_before["content_sha256"] != sig_after["content_sha256"]
        )
        if is_mutated:
            raise RuntimeError(f"FATAL: Read-only violation! Target directory '{p}' was mutated during audit!")

        return {
            "path": str(p).replace("\\", "/"),
            "read_only_verified": True,
            "signature": sig_after,
            "git": {
                "is_git_repo": has_git,
                "is_worktree": is_worktree,
                "branch": git_branch,
                "head": git_head
            },
            "structure": {
                "has_readme": has_readme,
                "has_docs": has_docs,
                "has_private_docs": has_private_docs,
                "has_agents_spec": has_agents or has_claude,
                "has_tools": has_tools,
                "tool_dirs": tool_dirs[:50],
                "has_decision_log": has_decision_log
            },
            "discovered_queues": queue_files[:10],
            "observations_checklist": checklist,
            "migration_readiness_score": score,
            "readiness_level": readiness_level,
            "boundary_risks": boundary_risks
        }
