"""Onboarding of existing projects onto BuildBible (WeLizard/BuildBible#1, docs/VISION.md).

Step 1, ``observe``: a strictly read-only inventory of how a project is already
run — work queues, questions, decisions, pipeline, agent setup, documentation —
plus the ambiguities the owner has to resolve. Nothing is written into the
observed project. The detectors use generic project-management vocabulary only;
the core knows no specific project (BB-19).
"""
from .observe import observe_project, render_markdown

__all__ = ["observe_project", "render_markdown"]
