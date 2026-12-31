"""Canon Sync: local link and documentation coverage checks for a project."""
from __future__ import annotations

import re
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from .project_service import ProjectService
from .bible_service import BibleService
from ..core.models import QuestionStatus


class CanonSyncService:
    def __init__(self, project_service: ProjectService, bible_service: BibleService):
        self.project_service = project_service
        self.bible_service = bible_service

    def verify_project_canon(self, project_id: str) -> Dict[str, Any]:
        """Scans all markdown documents across project sources, verifies file references,
        checks questions/decisions ledger, and produces a portable verification report.
        """
        project = self.project_service.get_project(project_id)
        root = Path(project.root_path)

        # 1. Discover all markdown documentation files in project sources
        scanned_files: List[Path] = []
        for src in project.sources:
            src_path = Path(src.uri_or_path)
            if src_path.exists():
                for md_file in src_path.rglob("*.md"):
                    # Exclude node_modules, .git, venv, and cache
                    rel = str(md_file).replace("\\", "/")
                    if any(x in rel for x in ["/node_modules/", "/.git/", "/venv/", "/__pycache__/"]):
                        continue
                    scanned_files.append(md_file)

        # Sort for deterministic hashing
        scanned_files = sorted(list(set(scanned_files)), key=lambda p: str(p))

        # 2. Extract and verify markdown links and images
        link_pattern = re.compile(r'!?\[([^\]]*)\]\(([^)]+)\)')
        
        links_checked = 0
        external_links_skipped = 0
        broken_links: List[Dict[str, Any]] = []
        hasher = hashlib.sha256()

        for md_file in scanned_files:
            rel_path = str(md_file.relative_to(root) if md_file.is_relative_to(root) else md_file).replace("\\", "/")
            try:
                content_bytes = md_file.read_bytes()
                # BB-25: Hash relative paths and byte lengths alongside content to detect renames/moves
                hasher.update(f"PATH:{rel_path}:BYTES:{len(content_bytes)}\n".encode("utf-8"))
                hasher.update(content_bytes)
                hasher.update(b"\n---FILE_BOUNDARY---\n")
                content = content_bytes.decode("utf-8", errors="replace")
            except Exception as e:
                broken_links.append({
                    "file": rel_path,
                    "line": 1,
                    "target": str(md_file),
                    "error": f"Failed to read file: {e}"
                })
                continue

            lines = content.splitlines()
            for line_idx, line in enumerate(lines, 1):
                for match in link_pattern.finditer(line):
                    target = match.group(2).strip()

                    # BB-25: Separate external links metric from local file link verification
                    if target.startswith(("http://", "https://", "mailto:", "#", "javascript:")):
                        external_links_skipped += 1
                        continue

                    # Strip anchor if present
                    path_part = target.split("#")[0]
                    if not path_part:
                        continue

                    links_checked += 1

                    # Strip file:/// if present
                    if path_part.startswith("file:///"):
                        clean_target = path_part.replace("file:///", "")
                        target_path = Path(clean_target)
                    else:
                        # Relative to the containing markdown file
                        target_path = (md_file.parent / path_part).resolve()

                    if not target_path.exists():
                        broken_links.append({
                            "file": rel_path,
                            "line": line_idx,
                            "target": target,
                            "error": f"Referenced file or asset '{path_part}' does not exist on disk"
                        })

        # 3. Check Questions & Decisions status
        questions = self.bible_service.list_questions(project_id)
        open_questions = [q for q in questions if q.status == QuestionStatus.OPEN]
        unapplied_questions = [q for q in questions if q.status == QuestionStatus.ANSWERED]
        decisions = self.bible_service.list_decisions(project_id)

        evidence_hash = hasher.hexdigest()

        # BB-25: 0 documents reports NOT_CHECKED (not fake HEALTHY)
        if len(scanned_files) == 0:
            status_label = "NOT_CHECKED"
            is_healthy = False
        elif len(broken_links) > 0 or len(unapplied_questions) > 0:
            status_label = "DRIFT_DETECTED"
            is_healthy = False
        else:
            status_label = "HEALTHY"
            is_healthy = True

        # 4. Generate structured evidence markdown per VERIFICATION_EVIDENCE.md
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        evidence_md = f"""# Canon Sync Verification Evidence

**Project:** `{project.name}` (`{project_id}`)  
**Status:** `{status_label}`  
**Verified At:** `{now_str}`  
**Content SHA-256:** `{evidence_hash[:16]}...`

---

## 1. Summary of Verification

- **Scanned Documents:** {len(scanned_files)} files
- **Verified Local References:** {links_checked} links & assets
- **External Links Skipped:** {external_links_skipped} remote URLs
- **Broken References:** {len(broken_links)} defects
- **Active Decisions:** {len(decisions)} accepted ADRs
- **Questions Ledger:** {len(open_questions)} open, {len(unapplied_questions)} pending application

## 2. Defects & Drift Found

"""
        if broken_links:
            evidence_md += "| Source File | Line | Target Link | Reason |\n|---|---|---|---|\n"
            for b in broken_links:
                evidence_md += f"| `{b['file']}` | {b['line']} | `{b['target']}` | {b['error']} |\n"
        elif len(scanned_files) == 0:
            evidence_md += "⚠️ No documentation files found in registered sources. Verification scope was empty (NOT_CHECKED).\n"
        elif len(unapplied_questions) > 0:
            evidence_md += f"⚠️ {len(unapplied_questions)} answered questions have not been applied to canonical docs (semantic drift).\n"
        else:
            evidence_md += "✅ No broken references, missing assets, or dangling links found. All canonical targets exist on disk.\n"

        evidence_md += f"""
---

## 3. Method and Scope Limitations

- Scanned all local project sources registered under BuildBible.
- Absolute URIs and remote HTTP/HTTPS endpoints were excluded from local existence checks ({external_links_skipped} skipped).
- Verification conforms to `VERIFICATION_EVIDENCE.md` contract.
"""

        return {
            "project_id": project_id,
            "status": status_label,
            "is_healthy": is_healthy,
            "docs_scanned": len(scanned_files),
            "scanned_documents_count": len(scanned_files),
            "links_checked": links_checked,
            "external_links_skipped": external_links_skipped,
            "total_links_verified": links_checked,
            "broken_links_count": len(broken_links),
            "broken_links": broken_links,
            "open_questions_count": len(open_questions),
            "unapplied_questions_count": len(unapplied_questions),
            "decisions_count": len(decisions),
            "evidence_hash": evidence_hash,
            "evidence_markdown": evidence_md
        }
