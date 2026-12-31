"""Versioned operations for the local discovery pilot. No child starts on import."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs

class SheetParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    columns: int = Field(default=2, ge=1, le=4)


class LocaleParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    placeholders: bool = True


def make_sheet(inputs, params, out):
    from ..sheet_action import make_sheet
    return make_sheet(inputs, params, out)


def compare_locales(inputs, params, out):
    from ..locale_client import compare_locales
    return compare_locales(inputs, params, out)


PILOT_OPERATIONS = {op.id: jobs.register(op) for op in (
    jobs.Operation("contact-sheet.v1", "Контакт-лист PNG", ["first"], SheetParams, make_sheet,
                   ["sheet"], optional=["second", "third", "fourth"], derives=True, version=1),
    jobs.Operation("locale-check.v1", "Проверка локализаций", ["reference", "translation"],
                   LocaleParams, compare_locales, ["report"], derives=True, version=1),
)}


def configure(state_dir):
    """As every module of the workbench does: whoever loads the operations gets these too, not only the first one to import the module."""
    for operation in PILOT_OPERATIONS.values():
        jobs.register(operation)
