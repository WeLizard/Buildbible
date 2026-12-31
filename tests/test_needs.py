"""The dictionary of needs (P.3, V-149): one need — one tool, a tool on the computer is never called a gap."""
from __future__ import annotations

import json

import pytest

from buildbible.onboarding import agent_clients, catalog, jobs, machine_tools as mt, needs, programs, wizard
from buildbible.onboarding.detect import load_detectors


def _registry(tmp_path, *present):
    """The catalogs' own rows on a computer where nothing is installed, plus the named tools."""
    rows = {r["id"]: dict(r) for r in needs.catalog_rows()}
    for cid, entry in programs.load().items():
        kind = "page" if entry["kind"] == "page" else "program"
        rows[f"{kind}:{cid}"] = {"id": f"{kind}:{cid}", "title": entry["title"], "kind": kind, "status": "not_found",
                                 "needs": entry.get("needs"), "site": entry.get("site")}
    for ref in present:
        row = rows.setdefault(ref, {"id": ref, "title": ref.split(":", 1)[1], "kind": ref.split(":", 1)[0]})
        row["status"] = "on_pc"
    return list(rows.values())


def _cover(name, rows, **more):
    state, row = needs.cover(needs.find(name), {r["id"]: r for r in rows}, **more)
    return state, row and row["id"]


def test_the_dictionary_is_valid_and_every_tool_it_names_exists(tmp_path):
    raw = json.loads(needs.BUILTIN.read_text(encoding="utf-8"))
    assert needs.validate(raw) == []
    known = {"program": set(), "page": set(), "candidate": {c["id"] for c in catalog.load_catalog()["candidates"]},
             "agent_client": {c["id"] for c in agent_clients.load(connectors=("claude", "codex"))}}
    for cid, entry in programs.load().items():
        known["page" if entry["kind"] == "page" else "program"].add(cid)
    jobs.load_operations(tmp_path / "state")
    known["tool"] = {t["id"] for t in jobs.describe_tools(every=True)}
    for need in needs.load():
        for ref in need["by"]:
            kind, ident = ref.split(":", 1)
            assert kind not in known or ident in known[kind], f"{need['id']}: {ref} is not in the catalogs"


def test_every_need_the_data_names_is_in_the_dictionary():
    named = {n for q in wizard.load_catalog().questions for o in q.options for n in o.effects.needs}
    named |= {n for d in load_detectors() for n in d.get("needs") or []}
    assert sorted(n for n in named if needs.find(n) is None) == []


def test_a_tool_on_the_computer_is_never_called_a_gap(tmp_path):
    """Whatever tool of the dictionary is present, its need is covered; and no catalog claims to cover
    a need that the dictionary calls a gap."""
    for need in needs.load():
        for ref in need["by"]:
            if ref.startswith("candidate:"):
                continue
            state, row = _cover(need["id"], _registry(tmp_path, ref.replace("*", "x")))
            assert state == "here", (need["id"], ref, row)
    gaps = [n for n in needs.load() if not n["by"]]
    assert gaps, "honest gaps are named"
    offered = {n.casefold() for c in catalog.load_catalog()["candidates"] for n in c["needs"]}
    offered |= {n.casefold() for e in programs.load().values() for n in e.get("needs") or []}
    for need in gaps:
        for name in (need["title"], *need.get("aliases", [])):
            assert name.casefold() not in offered, f"«{name}» is a gap in the dictionary, but a catalog covers it"


def test_what_the_owner_called_scarce_is_shown_as_present(tmp_path):
    """The measured complaint: a slicer, sound, dialogues and enemy AI were on the computer and named gaps."""
    rows = _registry(tmp_path, "program:orca-slicer", "tool:sound-fx", "skill:dialogue-systems", "skill:game-ai")
    shelves = needs.shelves([{"need": n, "from": "проверка"} for n in (
        "слайсер с профилем принтера", "работа со звуком", "диалоги и квесты", "ИИ противника", "нормоконтроль")], rows)
    assert {i["ref"] for i in shelves["connect"]} == {
        "program:orca-slicer", "tool:sound-fx", "skill:dialogue-systems", "skill:game-ai"}
    assert [g["need"] for g in shelves["gaps"]] == ["нормоконтроль"] and shelves["get"] == []


def test_the_best_present_one_is_taken_and_two_needs_share_a_tool(tmp_path):
    rows = _registry(tmp_path, "program:bambu-studio", "program:orca-slicer", "skill:game-ai")
    assert _cover("слайсер с профилем принтера", rows) == ("here", "program:orca-slicer"), "best first, one is enough"
    shelves = needs.shelves([{"need": "ИИ противника", "from": "Противник"},
                             {"need": "поиск пути для многих юнитов", "from": "В реальном времени"}], rows)
    assert len(shelves["connect"]) == 1
    assert shelves["connect"][0]["for"] == ["ИИ противника", "поиск пути для многих юнитов"]
    assert shelves["connect"][0]["from"] == ["Противник", "В реальном времени"]


def test_what_is_missing_says_where_it_comes_from(tmp_path):
    shelves = needs.shelves([{"need": n, "from": ""} for n in (
        "проверка веб-интерфейса", "редактор Godot", "управление Unity")], _registry(tmp_path))
    got = {i["ref"]: i for i in shelves["get"]}
    browser = got["candidate:playwright-mcp"]
    assert browser["how"] == "install" and browser["install"] == "mcp" and browser["license"]
    assert browser["data_leaves_machine"] in (True, False)
    assert got["program:godot"]["how"] == "site" and got["program:godot"]["site"].startswith("https://")
    assert got["candidate:unity-mcp"]["how"] == "site", "no recipe: its own installer, with a link"


def test_a_declined_candidate_is_not_offered_again(tmp_path):
    state = tmp_path / "state"
    catalog.decide(state, "playwright-mcp", "not_needed", "проверяю сам")
    rows = [r for r in _registry(tmp_path) if r["kind"] != "candidate"]
    decisions = json.loads((state / "registry.json").read_text(encoding="utf-8"))["decisions"]
    rows += mt.candidate_rows(catalog.load_catalog()["candidates"], decisions, {}, {})
    shelves = needs.shelves([{"need": "проверка веб-интерфейса", "from": ""}], rows,
                            handy=[{"need": "проверка веб-интерфейса", "from": ""}])
    assert shelves["get"] == [] and shelves["handy"] == []
    assert shelves["gaps"][0]["declined"], "the owner sees that it was his own decision"


def test_handy_things_stay_apart_from_the_needed_ones(tmp_path):
    rows = _registry(tmp_path, "skill:save-systems", "skill:game-ai")
    wanted = [{"need": "ИИ противника", "from": "Противник"}]
    shelves = needs.shelves(wanted, rows, handy=[
        {"need": "сохранения", "from": "Стратегия"}, {"need": "ИИ противника", "from": "Стратегия"},
        {"need": "проверка баланса", "from": "Стратегия"}])
    assert [i["ref"] for i in shelves["handy"]] == ["skill:save-systems"], "not what is needed already, not a gap"
    assert shelves["handy"][0]["why"]


def test_a_tool_of_one_project_is_not_offered_to_others(tmp_path):
    rows = _registry(tmp_path) + [{"id": "tool:sound-fx", "title": "Звуки", "kind": "tool", "status": "on_pc",
                                   "limited": True, "projects": ["mine"]}]
    assert _cover("звук и музыка", rows, project="mine") == ("here", "tool:sound-fx")
    assert _cover("звук и музыка", rows, project="other")[1] != "tool:sound-fx"
    assert _cover("звук и музыка", rows)[1] != "tool:sound-fx", "a new project is not that project"


def test_a_need_out_of_the_dictionary_is_matched_word_for_word(tmp_path):
    shelves = needs.shelves([{"need": "Диаграммы из текста", "from": ""}, {"need": "симуляция толпы", "from": ""}],
                            _registry(tmp_path))
    assert [i["ref"] for i in shelves["get"]] == ["candidate:mermaid-cli"]
    assert [g["need"] for g in shelves["gaps"]] == ["симуляция толпы"]


@pytest.mark.parametrize("entry, message", [
    ({"id": "Bad Id", "title": "x", "by": []}, "bad need id"),
    ({"id": "a", "by": []}, "no title"),
    ({"id": "a", "title": "x", "by": ["exe:foo"]}, "registry ids"),
    ({"id": "a", "title": "x", "by": [], "url": "x"}, "unknown fields"),
])
def test_a_broken_entry_is_named(entry, message):
    assert any(message in p for p in needs.validate({"schema_version": needs.SCHEMA, "needs": [entry]}))
    twice = {"schema_version": needs.SCHEMA, "needs": [{"id": "a", "title": "Звук", "by": []},
                                                      {"id": "b", "title": "Другое", "aliases": ["звук"], "by": []}]}
    assert any("already belongs to a" in p for p in needs.validate(twice))
