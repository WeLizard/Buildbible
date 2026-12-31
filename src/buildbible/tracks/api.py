"""API for viewing and composing production tracks; no write operations."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .service import ProductionTracks, TrackLink


class SuggestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(min_length=1)


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(min_length=1)
    track_ids: list[str] = Field(min_length=1)
    links: list[TrackLink] = Field(default_factory=list)


router = APIRouter(prefix="/api/tracks", tags=["production-tracks"])


def _catalog() -> ProductionTracks:
    try:
        return ProductionTracks()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("")
def list_tracks():
    return {"schema_version": "bb.track/1", "tracks": _catalog().list_tracks()}


@router.post("/suggest")
def suggest_tracks(request: SuggestRequest):
    return {
        "goal": request.goal,
        "candidates": _catalog().suggest(request.goal),
        "selection_confirmed": False,
    }


@router.post("/preview")
def preview_tracks(request: PreviewRequest):
    try:
        return _catalog().preview(request.goal, request.track_ids, request.links)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
