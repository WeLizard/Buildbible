"""LM Studio as the language host and the translator that asks it first (V-116, 2026-12-19).

The real ``lms`` is replaced by a fake ``_run``: the tests check the choice of model, the parsing of the
answer and the fallback to Argos, not LM Studio itself.
"""
from __future__ import annotations

import json
import subprocess
import threading

import pytest

from buildbible.extensions import lmstudio_host
from buildbible.extensions.motion_studio import translator
from buildbible.onboarding import services

LIST = [
    {"type": "llm", "modelKey": "some-coder-4b"},
    {"type": "llm", "modelKey": "translategemma-4b-it"},
    {"type": "embedding", "modelKey": "text-embedding-x"},
]


@pytest.fixture
def lms(tmp_path, monkeypatch):
    """A state dir whose runtime points at a fake lms; returns the list of calls made."""
    fake = tmp_path / "lms.exe"
    fake.write_bytes(b"")
    state = tmp_path / "state"
    state.mkdir()
    services.set_runtime(state, "lmstudio", {"lms": str(fake)})
    calls = []
    replies = {"chat": "\x1b[2KLoading model...\r\nA person walks forward calmly.\r\n"}

    def run(path, args, timeout):
        calls.append(args)
        if args[0] == "ls":
            return subprocess.CompletedProcess(args, 0, json.dumps(LIST), "")
        reply = replies["chat"]
        if isinstance(reply, Exception):
            raise reply
        return subprocess.CompletedProcess(args, 0, reply, "")

    monkeypatch.setattr(lmstudio_host, "_run", run)
    lmstudio_host._models_cache.clear()
    translator._cache.clear()
    monkeypatch.setattr(translator, "_lm_skip_until", 0.0)
    monkeypatch.delenv("BB_TRANSLATOR_PYTHON", raising=False)
    return state, calls, replies


def test_models_skip_embeddings_and_are_listed_once(lms):
    state, calls, _ = lms
    assert lmstudio_host.models(state) == ["some-coder-4b", "translategemma-4b-it"]
    lmstudio_host.models(state)
    assert sum(1 for c in calls if c[0] == "ls") == 1


def test_translation_model_is_found_or_named_in_the_runtime(lms):
    state, _, _ = lms
    assert lmstudio_host.translation_model(state) == "translategemma-4b-it"
    services.set_runtime(state, "lmstudio", {"translate_model": "some-coder-4b"})
    assert lmstudio_host.translation_model(state) == "some-coder-4b"
    services.set_runtime(state, "lmstudio", {"translate_model": "not-downloaded"})
    assert lmstudio_host.translation_model(state) is None


def test_chat_returns_the_answer_without_loading_lines(lms):
    state, calls, _ = lms
    answer = lmstudio_host.translate_ru_en(state, "Человек спокойно идёт вперёд", "About a walk.")
    assert answer == "A person walks forward calmly."
    chat = next(c for c in calls if c[0] == "chat")
    assert chat[1] == "translategemma-4b-it" and "--ttl" in chat
    assert "About a walk." in chat[3] and chat[3].endswith("Человек спокойно идёт вперёд")


def test_the_task_a_model_repeats_before_its_answer_is_not_part_of_the_translation(lms):
    state, calls, replies = lms
    replies["chat"] = "Переведите текст после черты.\r\n\r\n=====\r\n\r\nГотово: 14 проверок.\r\n\r\nНе сделано: экран.\r\n"
    assert lmstudio_host.translate_en_ru(state, "Done: 14 checks.\n\nNot done: the screen.") == "Готово: 14 проверок.\n\nНе сделано: экран."
    replies["chat"] = "Translate the text.\n=====\n\"A cat jumps.\"\n"
    assert lmstudio_host.translate_ru_en(state, "Кошка прыгает") == "A cat jumps."
    chat = [c for c in calls if c[0] == "chat"][-1]
    assert chat[chat.index("-s") + 1] == " ", "the command's own system prompt would be translated as well"


def test_missing_lms_is_reported_not_raised(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    services.set_runtime(state, "lmstudio", {"lms": str(tmp_path / "nope.exe")})
    info = lmstudio_host.probe(state)
    assert info["ready"] is False and info["runtime_key"] == "lmstudio"


def test_translator_asks_lm_studio_first_without_argos(lms):
    state, _, _ = lms
    info = translator.probe_translator(state, force=True)
    assert info["ready"] is True and info["engine"] == "lmstudio", info
    assert info["runtime_key"] == "translator" and info["lmstudio"]["model"] == "translategemma-4b-it"
    assert translator.translate_ru_en("Человек спокойно идёт вперёд", state) == "A person walks forward calmly."
    assert translator.translate_ru_en("walks", state) == "walks"


def test_translator_names_both_reasons_when_nothing_answers(lms):
    state, _, replies = lms
    replies["chat"] = lmstudio_host.LMStudioError("LM Studio не ответил за 180 с")
    with pytest.raises(ValueError) as caught:
        translator.translate_ru_en("Кошка прыгает", state)
    assert "Argos" not in str(caught.value) or "LM Studio не ответил" in str(caught.value)
    assert "LM Studio не ответил за 180 с" in str(caught.value)


def test_a_russian_answer_is_not_taken_as_a_translation(lms):
    state, _, replies = lms
    replies["chat"] = "Кошка прыгает"
    with pytest.raises(ValueError, match="не английский"):
        translator.translate_ru_en("Кошка прыгает", state)


def test_the_page_does_not_wait_for_the_whole_translator_to_load(tmp_path, monkeypatch):
    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    monkeypatch.setenv("BB_TRANSLATOR_PYTHON", str(python))
    monkeypatch.setattr(translator, "_PROBE_CACHE", {})
    asked, go, done = [], threading.Event(), threading.Event()

    def ask(py_path, state_dir, code):
        asked.append(code)
        if code == translator._FOUND:
            return None
        go.wait(10)
        return "Нет модуля argostranslate.translate: no torch"

    monkeypatch.setattr(translator, "_ask", ask)
    load = translator._load_argos
    monkeypatch.setattr(translator, "_load_argos", lambda *a: (load(*a), done.set())[0])
    first = translator._probe_argos(tmp_path)
    assert first["ready"] and "проверяю" in first["detail"]
    translator._probe_argos(tmp_path)
    assert len([c for c in asked if c != translator._FOUND]) == 1  # one load for all who ask meanwhile
    go.set()
    assert done.wait(10)
    told = translator._probe_argos(tmp_path)
    assert told["ready"] is False and "no torch" in told["detail"]
