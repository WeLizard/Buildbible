"""The services refuse in English for agents; the owner of the Studio reads the same refusal in Russian."""
import ast
import re
from pathlib import Path

import pytest

from buildbible.onboarding.owner_words import said

SRC = Path(__file__).resolve().parents[1] / "src" / "buildbible"
COVERED = ["onboarding/claims.py", "onboarding/queue_identity.py", "onboarding/evidence_scope.py", "onboarding/changes.py",
           "onboarding/stage_work.py", "onboarding/route.py", "onboarding/runs.py", "onboarding/work.py",
           "onboarding/feedback.py", "onboarding/feedback_work.py", "onboarding/feedback_signals.py",
           "onboarding/feedback_duty.py", "server/feedback_routes.py", "server/duty_routes.py"]
RUSSIAN = re.compile("[А-Яа-яЁё]")


def spoken(node: ast.AST) -> list:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return ["".join(v.value if isinstance(v, ast.Constant) else "7" for v in node.values)]
    return []


def refusals(path: Path) -> list:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            for arg in [*node.exc.args, *(k.value for k in node.exc.keywords)]:
                out += [(node.lineno, text) for text in spoken(arg) if re.search("[A-Za-z]{3}", text)]
    return out


@pytest.mark.parametrize("name", COVERED)
def test_every_refusal_has_words_for_the_owner(name):
    found = refusals(SRC / name)
    assert found
    silent = [(line, text) for line, text in found if not RUSSIAN.search(said(text))]
    assert silent == []


def test_every_reason_a_check_is_not_tied_to_the_files_has_words_too():
    found = []
    for name in ("onboarding/evidence_scope.py", "onboarding/work.py"):
        for node in ast.walk(ast.parse((SRC / name).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "reason":
                        found += spoken(value)
            elif isinstance(node, ast.Call) and getattr(node.func, "id", None) == "unknown":
                found += [text for arg in node.args for text in spoken(arg)]
    assert len(found) > 10
    assert [text for text in found if not RUSSIAN.search(said(text))] == []


@pytest.mark.parametrize("text, expected", [
    ("T-1: already held by agent:worker; explicit handoff is required.", "уже делает агент worker"),
    ("Task is already held by owner; explicit owner handoff is required.", "делаете вы сами"),
    ("T-1: claim refused; task is accepted. Ask the owner.", "верните её на доработку"),
    ("T-1: claim refused; task is conflict. Ask the owner.", "взялись двое"),
    ("T-1: result changed since review; reload before deciding.", "Посмотрите заново"),
    ("summary must be a non-empty string of at most 12000 characters", "«Что сделано», не длиннее 12000"),
    ("title: expected nonempty text up to 200 characters", "«Заголовок», не длиннее 200"),
    ("Evidence input is not a regular file: docs", "«docs» — не файл"),
    ("ЗАД-1: already held by agent:Клод; explicit handoff is required.", "уже делает агент Клод"),
    ("Linked or reparse evidence input refused: модель.blend", "«модель.blend» — ссылка"),
    ("Invalid agent: 'Старший художник'", "Имя исполнителя «Старший художник» не подходит"),
    ("successor: expected nonempty text up to 64 characters", "«Кто продолжит», не длиннее 64"),
    ("Invalid track manifest 'broken.json': Track 'custom' has no terminal stage", "«broken.json» не подходит: Track 'custom' has no terminal stage"),
    ("BB-A-B: alternate queue identity for BB-A-B; inspect task_status for T-9, do not create a replacement.", "под кодом T-9"),
])
def test_the_words_say_what_happened(text, expected):
    assert expected in said(text)


def test_what_has_no_rule_or_is_russian_or_is_data_stays():
    assert said("Something else entirely") == "Something else entirely"
    assert said("Напишите текст") == "Напишите текст"
    assert said("Файл задач Invalid state.json не читается") == "Файл задач Invalid state.json не читается"
    # a name of a program or a list of what is supported is worth more to the reader than a general phrase
    assert said("Unknown client: foo; supported: a, b") == "Unknown client: foo; supported: a, b"
    assert said({"error": "ConflictError"}) == {"error": "ConflictError"}
