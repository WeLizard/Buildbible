"""`tidy`: a lossless proposal to bring a messy queue into a conventional shape, written to the companion."""
import hashlib
import json
from collections import Counter
from datetime import date

from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.tidy import propose_tidy, tidy_companion


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


HANDOFF = ("# Handoff\n\n> Источник правды очереди. См. [историю](#история-выпуска).\n\n## Роль файла\n\n- текущая очередь\n\n"
           "## Актуальная очередь\n\n| Область | Результат | Осталось |\n|---|---|---|\n"
           "| Экспорт | Команда есть | Живой диалог |\n| Шероховатость | Подтверждено владельцем | Не возвращаться |\n\n"
           "### История выпуска\n\n- 01.10 сделано A\n- 02.10 сделано B\n\n## Старая очередь\n\n- [ ] давнее\n")


def test_table_queue_split_is_lossless_and_marks_unknown_status(tmp_path):
    product = tmp_path / "product"
    _write(product, "agents/handoff.md", HANDOFF)
    t = propose_tidy(product, "agents/handoff.md", today=date(2026, 10, 14))
    queue, archive = t["files"]["agents/handoff.md"], t["files"][t["archive"]]
    assert t["archive"] == "agents/archive/handoff-history-2026-10-14.md"
    assert "| Экспорт | уточнить | Команда есть | Живой диалог |" in queue
    assert "| Область | Статус | Результат | Осталось |" in queue
    assert "сделано A" not in queue and "сделано A" in archive and "давнее" in archive
    assert t["status_to_fill"] == 2 and t["lost_lines"] == []
    assert t["broken_anchors"] == ["история-выпуска"]
    original = [l for l in HANDOFF.splitlines() if not l.startswith("|")]
    combined = Counter(queue.splitlines()) + Counter(archive.splitlines())
    assert all(combined[l] >= n for l, n in Counter(original).items())


def test_checkbox_queue_moves_closed_items_with_their_lines(tmp_path):
    product = tmp_path / "product"
    _write(product, "TASKS.md", "# TASKS\n\n- [ ] **Открытая.**\n- [x] **Готовая.**\n  подробности готовой\n"
                                "- [~] **В работе.**\n\n## История\n\n- [x] старое\n")
    t = propose_tidy(product, "TASKS.md", today=date(2026, 10, 14))
    queue, archive = t["files"]["TASKS.md"], t["files"][t["archive"]]
    assert "Открытая" in queue and "В работе" in queue
    assert "Готовая" in archive and "подробности готовой" in archive and "старое" in archive
    assert "Готовая" not in queue and t["status_to_fill"] == 0 and t["lost_lines"] == []


def test_tidy_writes_only_to_the_companion(tmp_path):
    product = tmp_path / "product"
    _write(product, "AGENTS.md", "Очередь — `agents/handoff.md`.\n")
    _write(product, "agents/handoff.md", HANDOFF)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    before = _content(product)
    summary = tidy_companion(companion)
    assert _content(product) == before
    assert (companion / "tidy" / "patch.diff").read_text(encoding="utf-8").startswith("--- a/agents/handoff.md")
    assert json.loads((companion / "tidy" / "tidy.json").read_text(encoding="utf-8"))["lost_lines"] == []
    assert "уточнить" in (companion / "tidy" / "PLAN.md").read_text(encoding="utf-8")
    assert summary["changed"] is True
