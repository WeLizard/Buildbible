"""Owner-managed capability manifests. Runtime requests never supply Python import paths."""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..storage.safe_io import atomic_update_file_cas


class CapabilityManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    id: str = Field(pattern=r"^local\.[a-z][a-z0-9._-]{0,62}$")
    version: int = Field(ge=1, le=999999)
    kind: Literal["skill", "operation"]
    title: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=300)
    tags: str = Field(min_length=1, max_length=1000)
    index: str = Field(default="", max_length=4000)
    instruction: str = Field(min_length=1, max_length=24000)
    distribution: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}$")

    @model_validator(mode="after")
    def check_provider(self):
        if (self.kind == "operation") != bool(self.distribution):
            raise ValueError("Для операции укажите distribution установленного пакета. Для навыка оно не требуется.")
        return self


def _decode(raw, member):
    if raw is None:
        return {"format": 1, member: {}}
    try:
        data = json.loads(raw)
        if (isinstance(data, dict) and type(data.get("format")) is int and data["format"] == 1
                and isinstance(data.get(member), dict)):
            return data
    except (ValueError, TypeError):
        pass
    raise ValueError(f"Повреждён локальный реестр ({member}). Проверьте файл состояния.")


def _path(state_dir, filename):
    return Path(state_dir) / "workbench" / filename


def _load(path, member):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = None
    return _decode(raw, member)[member]


def local_records(state_dir):
    if state_dir is None:
        return {}
    records = _load(_path(state_dir, "discovery-catalog.json"), "entries")
    if len(records) > 1000:
        raise ValueError("Слишком много записей в локальном реестре")
    for name, item in records.items():
        if not isinstance(item, dict):
            raise ValueError("Повреждена запись локального реестра")
        fields = {k: v for k, v in item.items() if k not in ("guide_sha", "requires")}
        CapabilityManifest.model_validate({**fields, "instruction": "registered"})
        if item.get("id") != name or item.get("requires") != []:
            raise ValueError("Повреждена запись локального реестра")
        _guide_path(state_dir, item.get("guide_sha"))
    return records


def _bytes(data):
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")


def _guide_path(state_dir, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Неверный отпечаток инструкции")
    return _path(state_dir, "discovery-guides") / (digest + ".md")


def import_manifest(state_dir, manifest: CapabilityManifest):
    from .jobs import Conflict

    values = manifest.model_dump()
    body = values.pop("instruction").encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    values.update(guide_sha=digest, requires=[])

    def publish(raw):
        doc = _decode(raw, "entries")
        entries = doc["entries"]
        old = entries.get(manifest.id)
        if old is not None and old != values and manifest.version <= old["version"]:
            raise Conflict("Уже есть эта или более новая версия. Для изменения повысьте version.")
        if old is None and len(entries) >= 1000:
            raise ValueError("В библиотеке уже 1000 локальных возможностей")
        # Publish the immutable guide before making its version visible to readers.
        atomic_update_file_cas(_guide_path(state_dir, digest), lambda _: body)
        entries[manifest.id] = values
        return _bytes(doc)

    atomic_update_file_cas(_path(state_dir, "discovery-catalog.json"), publish)
    return {"id": manifest.id, "version": manifest.version}


def guide(state_dir, entry):
    try:
        body = _guide_path(state_dir, entry["guide_sha"]).read_bytes()
    except FileNotFoundError as exc:
        raise ValueError("Файл инструкции отсутствует") from exc
    if hashlib.sha256(body).hexdigest() != entry["guide_sha"]:
        raise ValueError("Инструкция изменилась после регистрации")
    return body.decode("utf-8")


def _project_versions(doc, companion):
    current = doc.get(str(Path(companion).resolve()), {})
    if not isinstance(current, dict) or any(type(value) is not int for value in current.values()):
        raise ValueError("Повреждены проектные разрешения")
    return current


def grants(state_dir, companion):
    if state_dir is None or companion is None:
        return {}
    return _project_versions(_load(_path(state_dir, "discovery-grants.json"), "companions"), companion)


def change_grant(state_dir, companion, capability, allowed, expected):
    from .jobs import Conflict

    def change(raw):
        doc = _decode(raw, "companions")
        companions = doc["companions"]
        project = str(Path(companion).resolve())
        current = _project_versions(companions, companion)
        if current.get(capability) == allowed:
            return _bytes(doc)
        if current.get(capability) != expected:
            raise Conflict("Разрешение уже изменено. Обновите список.")
        if allowed is None:
            current.pop(capability, None)
        else:
            current[capability] = allowed
        if current:
            companions[project] = current
        else:
            companions.pop(project, None)
        return _bytes(doc)

    atomic_update_file_cas(_path(state_dir, "discovery-grants.json"), change)


@lru_cache(maxsize=1)
def _providers():
    grouped = {}
    for ep in entry_points(group="buildbible.capability"):
        grouped.setdefault(ep.name, []).append(ep)
    return grouped


def provider(entry):
    name = f"{entry['id']}.v{entry['version']}"
    def normalize(value):
        return re.sub(r"[-_.]+", "-", value).lower()

    found = [ep for ep in _providers().get(name, [])
             if ep.dist and normalize(ep.dist.metadata["Name"]) == normalize(entry["distribution"])]
    if len(found) != 1:
        raise ValueError(f"Нужна одна установленная точка входа {name} из пакета {entry['distribution']}.")
    return found[0]
