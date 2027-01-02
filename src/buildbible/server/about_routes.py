"""A report about BuildBible itself: what a report asks and its text without anything personal. Nothing is sent from here."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import reporting


class ReportDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(max_length=40)
    title: str = Field(default="", max_length=300)
    fields: Dict[str, Annotated[str, Field(max_length=reporting.MOST)]] = Field(default_factory=dict, max_length=20)


class SharingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer: bool


def register_about_routes(app: FastAPI, state_dir: Optional[Path]) -> None:
    @app.get("/api/about")
    def about():
        """The version, the system and where BuildBible lives for everybody."""
        known = reporting.community()
        return {"facts": reporting.facts(), "repository": known["repository"], "kinds": known["kinds"], "offer": reporting.may_offer(state_dir),
                "guides": {name: f"{known['repository']}/blob/HEAD/{path}" for name, path in known["guides"].items()}}

    @app.post("/api/about/sharing")
    def sharing(req: SharingRequest):
        """May agents ask, once about a thing, whether to offer it to everybody."""
        reporting.set_offer(req.offer, state_dir)
        return {"offer": reporting.may_offer(state_dir)}

    @app.post("/api/about/draft")
    def draft(req: ReportDraftRequest):
        """The report as it would leave this computer, and the address of the form with it. The person opens it, not we."""
        try:
            return reporting.draft(req.kind, req.fields, req.title, state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
