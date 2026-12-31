"""«Где искать»: the map of directions, tools with their replacements, and outside places opened on the right words."""
from __future__ import annotations

import copy
import json

import pytest
from conftest import owner_client
from fastapi.testclient import TestClient

from buildbible.onboarding import catalog, environment, needs, reporting, where_to_look as where
from buildbible.server.app import create_app


def _env(vram=None, tools=("python",), system="Windows"):
    gpus = [{"vendor": "nvidia", "name": "GPU", "vram_gb": vram}] if vram else []
    return {"hardware": {"gpus": gpus, "ram_gb": 32, "disk_free_gb": 200, "tier": "t"}, "tools": dict.fromkeys(tools, "x"),
            "os": {"system": system}}


def _need(told, topic, need):
    return next(n for t in told["topics"] if t["id"] == topic for n in t["needs"] if n["id"] == need)


def test_the_map_is_valid_and_every_direction_can_be_searched():
    data = json.loads(where.BUILTIN.read_text(encoding="utf-8"))
    assert where.validate(data) == []
    places = {p["id"]: p for p in data["places"]}
    for topic in data["topics"]:
        assert sum("search" in places[p] for p in topic["places"]) >= 3, topic["id"]
    in_topics = {n for t in data["topics"] for n in t["needs"]}
    honest = [n["id"] for n in needs.load() if not n["by"]]
    assert set(honest) <= in_topics, "what nothing covers is exactly what has to be looked for"
    assert all(n.get("words") for n in needs.load() if n["id"] in in_topics and not n["by"])


@pytest.mark.parametrize("change, message", [
    (lambda d: d["topics"][0]["needs"].append("no-such-need"), "no need no-such-need"),
    (lambda d: d["topics"][0]["places"].append("nowhere"), "no place nowhere"),
    (lambda d: d["places"][0].update(search="https://a.example/?q="), "one {q}"),
    (lambda d: d["places"][0].update(url="http://a.example"), "https"),
    (lambda d: d["places"].append({"id": "unused", "title": "x", "url": "https://x.example", "about": "x"}), "no direction leads here"),
])
def test_a_broken_map_is_named(change, message):
    data = copy.deepcopy(json.loads(where.BUILTIN.read_text(encoding="utf-8")))
    change(data)
    assert any(message in p for p in where.validate(data))


def test_words_are_put_into_the_address_safely():
    place = {"url": "https://a.example", "search": "https://a.example/s?q={q}&x=1"}
    assert where.address(place, " text to  motion ") == "https://a.example/s?q=text+to+motion&x=1"
    assert where.address(place, "a&b=c#d") == "https://a.example/s?q=a%26b%3Dc%23d&x=1"
    assert where.address(place, "") == where.address({"url": place["url"]}, "words") == "https://a.example"


def test_what_the_computer_cannot_run_goes_last_and_says_why(tmp_path):
    small = _need(where.guide(tmp_path, _env(8)), "models-3d", "image-to-model")["options"]
    big = _need(where.guide(tmp_path, _env(24)), "models-3d", "image-to-model")["options"]
    assert {o["ref"] for o in small} == {o["ref"] for o in big} and len(big) > 3, "nothing is hidden, replacements are named"
    states = [o["state"] for o in small]
    assert states == sorted(states, key=["here", "offer", "unfit", "declined"].index) and "unfit" in states
    assert all("видеопамяти" in o["why"] for o in small if o["state"] == "unfit")
    assert not [o for o in big if o["state"] == "unfit"]
    assert any(o.get("vram_unknown") for o in big), "a guess is not called a fit"
    assert all(o["license"] and o["site"] for o in big if o["ref"].startswith("candidate:"))


def test_a_refused_tool_stays_refused_and_present_ones_come_first(tmp_path):
    catalog.decide(tmp_path, "instant-meshes", "not_needed", "есть своё")
    kept = [{"id": "program:blender", "title": "Blender", "kind": "program", "status": "on_pc"},
            {"id": "candidate:instant-meshes", "title": "Instant Meshes", "kind": "candidate", "status": "not_installed"}]
    told = where.guide(tmp_path, _env(16), kept)
    assert _need(told, "models-3d", "modeling")["options"][0] == {"ref": "program:blender", "title": "Blender", "state": "here"}
    assert _need(told, "models-3d", "retopology")["options"][-1]["state"] == "declined"
    assert told["discuss"].startswith(reporting.community()["repository"] + "/discussions/")


def test_a_card_of_sixteen_gigabytes_reports_a_little_less():
    assert environment.fits({"min_vram_gb": 16}, _env(15.9)) == (True, [])
    assert not environment.fits({"min_vram_gb": 16}, _env(12))[0]
    assert environment.fits({"tools": ["python3"]}, _env())[0], "on Windows Python answers to «python»"
    assert environment.beyond({"min_vram_gb": 8, "tools": ["node"]}, _env(8)) == [], "what can be installed is no obstacle"


def test_the_wizard_names_replacements_and_places_for_a_gap():
    rows = {r["id"]: r for r in needs.catalog_rows()}
    rows["candidate:autoremesher"]["unfit"] = "не то железо"
    shelves = needs.shelves([{"need": "ретопология", "from": ""}, {"need": "нормоконтроль", "from": ""}], rows.values())
    got = shelves["get"][0]
    assert got["ref"] == "candidate:retopoflow", "what this computer can run comes first"
    assert got["others"] and "AutoRemesher" not in got["others"]
    look = shelves["gaps"][0]["look"]
    assert 1 <= len(look) <= where.NEAREST and all(p["url"].startswith("https://") and "drawing+checker+cad" in p["url"] for p in look)


def test_an_agent_reads_a_direction_or_one_need(tmp_path):
    everything = where.told(tmp_path)
    assert "motion — Анимация" in everything
    one = where.told(tmp_path, "ретопология")
    assert "AutoRemesher" in one and "q=retopology" in one and "TRELLIS" not in one
    assert "q=quad+remesh" in where.told(tmp_path, "models-3d", "quad remesh")
    with pytest.raises(ValueError, match="models-3d"):
        where.told(tmp_path, "кулинария")


def test_the_screen_gets_the_map_only_when_asked(tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    assert TestClient(app).get("/api/catalog?where=1").status_code == 401
    client = owner_client(app)
    assert "where" not in client.get("/api/catalog").json()
    told = client.get("/api/catalog?where=1").json()["where"]
    options = _need(told, "video", "review")["options"]
    assert [o["ref"] for o in options] == ["tool:review-board"] and options[0]["state"] == "here"
