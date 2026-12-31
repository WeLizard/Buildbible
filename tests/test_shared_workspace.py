"""Tests for V-84 shared game-dev workspace ("Производство"), multi-source files, and draft capture."""
from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.core.models import AuthorityLevel
from buildbible.onboarding import jobs as wb_jobs, mcp_server, route as route_mod, workspace
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.copies import with_news
from buildbible.server.app import create_app
from buildbible.services.project_service import ProjectService
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.tracks.service import ProductionTracks


def _mini_glb_bytes() -> bytes:
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "RootBone"}],
        "animations": [{"name": "Idle", "channels": [], "samplers": []}],
    }
    raw = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    pad = (4 - len(raw) % 4) % 4
    chunk = raw + b" " * pad
    header = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(chunk))
    chunk_hdr = struct.pack("<II", len(chunk), 0x4E4F534A)
    return header + chunk_hdr + chunk


def _make_game_project(tmp_path: Path, *, with_game_route: bool = True):
    db_path = tmp_path / "studio.db"
    product = tmp_path / "game_product"
    engine_repo = tmp_path / "engine_repo"
    temp_dir = tmp_path / "scratch_temp"
    companion = tmp_path / "game_companion"

    product.mkdir()
    (product / "concepts").mkdir()
    (product / "concepts" / "hero_sketch.png").write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    (product / "export").mkdir()
    (product / "export" / "hero_avatar.glb").write_bytes(_mini_glb_bytes())
    (product / "legacy_dump").mkdir()
    (product / "legacy_dump" / "ambiguous_legacy_note.txt").write_text("legacy data", encoding="utf-8")
    (product / "renders" / "turntable").mkdir(parents=True)
    for idx in range(200):
        (product / "renders" / "turntable" / f"frame_{idx:03d}.png").write_bytes(b"png")

    engine_repo.mkdir()
    (engine_repo / "Assets" / "Scripts").mkdir(parents=True)
    (engine_repo / "Assets" / "Scripts" / "PlayerMove.cs").write_text("class PlayerMove {}", encoding="utf-8")

    temp_dir.mkdir()
    (temp_dir / "poses").mkdir()
    (temp_dir / "poses" / "walk_draft.glb").write_bytes(_mini_glb_bytes())

    adopted = adopt_project(product, companion, db_path=db_path)
    project_id = adopted["project_id"]

    svc = ProjectService(ProjectStore(DatabaseManager(db_path)))
    svc.add_source(
        project_id,
        "engine",
        "Движок",
        str(engine_repo),
        type="git_repo",
        authority=AuthorityLevel.CANONICAL,
    )
    svc.add_source(
        project_id,
        "temp",
        "Черновики",
        str(temp_dir),
        type="local_dir",
        authority=AuthorityLevel.PROPOSAL,
    )
    proj = svc.get_project(project_id)

    meta_file = companion / ".buildbible" / "project.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta["sources"] = [s.model_dump(mode="json") for s in proj.sources]
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    if with_game_route:
        route_mod.set_route(companion, "owner", "Выпустить тестовую сцену", ["game"])
    else:
        route_mod.set_route(companion, "owner", "Собрать CLI-библиотеку", ["software"])

    return db_path, project_id, product, engine_repo, temp_dir, companion


def test_track_catalog_game_areas_only():
    pt = ProductionTracks()
    game_ws = pt.workspace_spec("game")
    assert game_ws is not None
    assert [s["title"] for s in game_ws["stages"]] == [
        "Сырьё", "Промежуточное", "Готовое", "Неразобранное",
    ]
    assert [a["title"] for a in game_ws["areas"]] == [
        "Концепт и форма",
        "Моделирование",
        "Подготовка игровой модели",
        "Риг и движение",
        "Мир и уровни",
        "Игровые системы",
        "Экраны и интерфейс",
        "Звук и музыка",
        "Эффекты",
        "Документы и карточки",
        "Сборка и проверка",
    ]
    assert pt.workspace_spec("software") is None


def test_non_gamedev_track_keeps_workspace_disabled(tmp_path):
    _, _, _, _, _, companion = _make_game_project(tmp_path, with_game_route=False)
    assert workspace.workspace_summary(companion)["enabled"] is False
    ov = workspace.workspace_overview(companion)
    assert ov["enabled"] is False
    assert ov["areas"] == []


def test_multisource_shared_id_and_unsorted(tmp_path):
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    ov = workspace.workspace_overview(companion)
    assert ov["enabled"] is True
    assert any(s["id"] == "engine" for s in ov["sources"])
    assert any(s["id"] == "temp" and s["is_temp"] for s in ov["sources"])

    mod = workspace.workspace_area(companion, "modeling")
    prep = workspace.workspace_area(companion, "asset_prep")
    mod_item = next(i for i in mod["materials"]["items"] if i["name"] == "hero_avatar.glb")
    prep_item = next(i for i in prep["materials"]["items"] if i["name"] == "hero_avatar.glb")
    assert mod_item["id"] == prep_item["id"]
    assert set(mod_item["areas"]) >= {"modeling", "asset_prep"}

    # Check unsorted / legacy file handling (non-destructive)
    legacy_path = product / "legacy_dump" / "old_weird_notes.xyz"
    legacy_path.write_text("must survive untouched", encoding="utf-8")
    # Note: .xyz is not in INDEXED_EXTS unless known extension; add an unknown-path .txt or .log
    ambiguous = product / "legacy_dump" / "ambiguous_legacy_note.txt"
    ambiguous.write_text("legacy text stays intact", encoding="utf-8")
    workspace.invalidate_cache(companion)

    unsorted = workspace.workspace_area(companion, "unsorted")
    assert any(i["name"] == "ambiguous_legacy_note.txt" for i in unsorted["materials"]["items"])
    assert ambiguous.read_text(encoding="utf-8") == "legacy text stays intact"

    # Secondary repo file shows up in systems
    systems = workspace.workspace_area(companion, "systems")
    assert any(i["name"] == "PlayerMove.cs" and i["source_id"] == "engine" for i in systems["materials"]["items"])


def test_batch_200_outputs_group_and_individual_search(tmp_path):
    _, _, _, _, _, companion = _make_game_project(tmp_path)
    qa = workspace.workspace_area(companion, "build_qa")
    groups = qa["materials"]["groups"]
    turntable = next(g for g in groups if g["title"] == "turntable")
    assert turntable["is_group"] is True
    assert turntable["count"] == 200

    expanded = workspace.workspace_area(companion, "build_qa", group_id=turntable["group_id"], limit=250)
    assert expanded["materials"]["group_total"] == 200
    assert len(expanded["materials"]["group_items"]) == 200

    found = workspace.workspace_search(companion, "frame_137.png")
    assert found["total"] == 1
    assert found["items"][0]["name"] == "frame_137.png"
    assert found["items"][0]["group_id"] == turntable["group_id"]


def test_a_search_in_a_part_of_the_files_says_so(tmp_path, monkeypatch):
    """The index of a large source is cut; «nothing found» there does not mean the file is not in the project."""
    _, _, _, _, _, companion = _make_game_project(tmp_path)
    assert "not_all_of" not in workspace.workspace_search(companion, "nowhere.fbx")
    real = workspace._scan_source
    monkeypatch.setattr(workspace, "_scan_source", lambda src, *rest: (real(src, *rest)[0], src["id"] == "engine"))
    workspace.invalidate_cache(companion)
    assert workspace.workspace_search(companion, "nowhere.fbx")["not_all_of"] == ["engine"]


def _put(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def _areas_of(companion, *names: str):
    found = {}
    for name in names:
        hits = workspace.workspace_search(companion, name)["items"]
        assert [h["name"] for h in hits] == [name]
        found[name] = set(hits[0]["areas"])
    return found


def test_a_large_and_a_deep_folder_are_listed_whole(tmp_path):
    """The owner looks after the project through this list: a file that is not in it is a file he does not know about."""
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    _put(product, *(f"props/kit_{n // 50:02d}/prop_{n:04d}.glb" for n in range(1500)))
    _put(product, "a/b/c/d/e/f/g/h/i/j/k/l/deep_prop.glb")
    ov = workspace.workspace_overview(companion)
    assert ov["truncated_sources"] == []
    assert workspace.workspace_search(companion, "prop", kind="model")["total"] == 1501


def test_documents_sound_effects_and_screens_have_their_own_areas(tmp_path):
    _, _, product, engine_repo, _, companion = _make_game_project(tmp_path)
    _put(product, "docs/rules.md", "audio/steps/step_01.wav", "references/new_look.jpg")
    _put(engine_repo, "Assets/VFX/dust_puff.png", "Assets/UI/shop_screen.uxml", "Assets/Audio/theme.ogg")
    areas = _areas_of(companion, "rules.md", "step_01.wav", "new_look.jpg", "dust_puff.png", "shop_screen.uxml", "theme.ogg")
    assert areas["rules.md"] == {"docs"}
    assert areas["step_01.wav"] == areas["theme.ogg"] == {"sound"}
    assert "concept" in areas["new_look.jpg"]
    assert "effects" in areas["dust_puff.png"]
    assert "interface" in areas["shop_screen.uxml"]


def test_a_spare_rule_speaks_only_where_no_exact_one_does():
    rules = workspace._rules({"areas": [
        {"id": "spare", "material_rules": [{"stage": "source", "extensions": [".png"], "fallback": True}]},
        {"id": "exact", "material_rules": [{"stage": "ready", "path_globs": ["maps/**"], "extensions": [".png"]}]},
    ]})
    assert workspace._classify_item("maps/one.png", ".png", "image", rules, {}, is_temp=False, captured=False)[0] == ["exact"]
    assert workspace._classify_item("other/one.png", ".png", "image", rules, {}, is_temp=False, captured=False)[0] == ["spare"]


def test_a_note_beside_a_file_lies_where_the_file_lies(tmp_path):
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    _put(product, "loose/chair.glb", "loose/chair.json", "loose/chair notes.txt", "apart/alone.json")
    areas = _areas_of(companion, "chair.glb", "chair.json", "chair notes.txt", "alone.json")
    assert areas["chair.json"] == areas["chair notes.txt"] == areas["chair.glb"] != {"unsorted"}
    assert areas["alone.json"] == {"unsorted"}


def test_the_list_holds_the_work_and_not_the_records_of_the_studio(tmp_path):
    """A job leaves its result; the copy it was given, its own records and the journals of the Studio are not the owner's files."""
    _, _, _, _, _, companion = _make_game_project(tmp_path)
    job = "jobs/j-0123456789abcdef01234567"
    _put(companion, f"{job}/in/mesh/given.glb", f"{job}/worker.json", f"{job}/out/made.glb", f"{job}/out/poses.json",
         "conveyor/sync.json", "documents/ab12/20260101T000000Z-x.txt", "docs/plan.json", "docs/notes.md")
    (companion / job / "manifest.json").write_text('{"id": "j-0123456789abcdef01234567", "operation": "a-tool-of-old", "at": ""}', encoding="utf-8")
    workspace.invalidate_cache(companion)
    rows = {i["rel_path"]: i for i in workspace.workspace_search(companion, "", source_id="companion", limit=500)["items"]}
    assert {f"{job}/out/made.glb", f"{job}/out/poses.json", "docs/plan.json", "docs/notes.md"} <= set(rows)
    assert not [r for r in rows if "/in/" in r or r.startswith(("conveyor/", "documents/")) or r == f"{job}/worker.json" or r == f"{job}/manifest.json"]
    assert rows[f"{job}/out/made.glb"]["made_by"] == "a-tool-of-old" and rows["docs/notes.md"]["made_by"] is None
    assert workspace.workspace_search(companion, "a-tool-of-old made")["total"] == 1
    beside = workspace.workspace_resource(companion, rows[f"{job}/out/made.glb"]["id"])["links"]
    assert [(link["name"], link["relation"]) for link in beside] == [("poses.json", "same_job")]


def test_a_name_that_many_files_have_does_not_tie_them(tmp_path):
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    _put(product, "hero/robe.glb", "hero_old/robe.png", *(f"set_{n}/sheet.png" for n in range(9)), "set_0/sheet.json")
    workspace.invalidate_cache(companion)

    def beside(path):
        name = path.rsplit("/", 1)[-1]
        found = next(i for i in workspace.workspace_search(companion, name)["items"] if i["rel_path"] == path)
        return {link["rel_path"] for link in workspace.workspace_resource(companion, found["id"])["links"]}
    assert beside("hero/robe.glb") == {"hero_old/robe.png"}
    assert beside("set_0/sheet.png") == {"set_0/sheet.json"}


def test_every_row_can_be_reached_page_by_page(tmp_path):
    """Folders come first, then files; the pages together give each row once, and the screen knows how many there are."""
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    for folder in range(3):
        _put(product, *(f"models/set_{folder}/part_{folder}_{n:02d}.glb" for n in range(40)))
    for n in range(12):
        _put(product, f"models/single_{n:02d}/thing_{n:02d}.glb")
    whole = workspace.workspace_area(companion, "modeling", limit=500)
    rows = whole["counts"]["rows"]
    assert rows == len(whole["materials"]["groups"]) + len(whole["materials"]["items"])
    seen = []
    for offset in range(0, rows, 5):
        page = workspace.workspace_area(companion, "modeling", limit=5, offset=offset)["materials"]
        seen += [g["group_id"] for g in page["groups"]] + [i["id"] for i in page["items"]]
    assert len(seen) == len(set(seen)) == rows
    names = []
    for offset in range(0, 132, 50):
        page = workspace.workspace_search(companion, "*", kind="model", limit=50, offset=offset)
        names += [i["id"] for i in page["items"]]
    assert len(names) == len(set(names)) == page["total"]


def test_capture_draft_idempotent_and_survives_temp_cleanup(tmp_path):
    db_path, project_id, _, _, temp_dir, companion = _make_game_project(tmp_path)
    temp_glb = temp_dir / "poses" / "walk_draft.glb"
    assert temp_glb.is_file()

    first = workspace.workspace_capture_draft(
        companion, by="owner", source_id="temp", rel_path="poses/walk_draft.glb",
    )
    assert first["captured"] is True
    assert first["already_captured"] is False

    second = workspace.workspace_capture_draft(
        companion, by="owner", source_id="temp", rel_path="poses/walk_draft.glb",
    )
    assert second["captured"] is True
    assert second["already_captured"] is True
    assert second["resource_id"] == first["resource_id"]
    assert second["asset"]["sha"] == first["asset"]["sha"]

    # Delete original from temp and rebuild index from scratch
    temp_glb.unlink()
    workspace.invalidate_cache(companion)

    res_id = first["resource_id"]
    card = workspace.workspace_resource(companion, res_id)
    assert card["resource"]["captured"] is True
    assert card["resource"]["stage"] == "ready"
    assert card["inspect"]["model"]["animation_count"] == 1

    app = create_app(db_path=db_path)
    client = TestClient(app)
    headers = {"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}
    resp = client.get(
        f"/api/connected/{project_id}/file",
        params={"root": card["resource"]["viewer_root"], "path": card["resource"]["viewer_path"]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.content[:4] == b"glTF"


def test_a_captured_file_of_the_project_goes_on_after_it_like_any_copy(tmp_path):
    _, _, product, _, _, companion = _make_game_project(tmp_path)
    source = product / "captured.bin"
    source.write_bytes(b"\x01")
    take = lambda by="agent:a": workspace.workspace_capture_draft(companion, by=by, source_id="product", rel_path="captured.bin")  # noqa: E731
    news = lambda: [a for a in with_news(companion, wb_jobs.list_assets(companion)) if a["asset"] == first["asset_id"]][0].get("behind")  # noqa: E731
    first = take()
    source.write_bytes(b"\x02\x02")
    assert news() == {"source": "product", "path": "captured.bin"}
    second = take()
    assert second["asset_id"] == first["asset_id"] and second["asset"]["can_undo"] and news() is None
    source.write_bytes(b"\x03\x03\x03")
    assert news(), "the second capture is followed as the first one was"
    wb_jobs.undo(companion, "owner", first["asset_id"], second["asset"]["sha"])
    with pytest.raises(wb_jobs.Conflict):  # the owner has put it back
        take()
    assert take("owner")["asset"]["sha"] != first["asset"]["sha"]


def test_http_routes_multisource_security_and_mobile_guard(tmp_path):
    db_path, project_id, _, _, temp_dir, _ = _make_game_project(tmp_path)
    secret = temp_dir.parent / "outside_secret.txt"
    secret.write_text("top secret", encoding="utf-8")

    local_app = create_app(db_path=db_path, mobile_origin="https://bb.example.test")
    mobile_app = create_app(db_path=db_path, mobile_origin="https://bb.example.test", mobile_only=True)
    owner = TestClient(local_app)
    phone = TestClient(mobile_app)
    headers = {"X-BuildBible-Owner-Token": local_app.state.session_mgr.owner_token}

    ov_resp = owner.get(f"/api/connected/{project_id}", headers=headers)
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    assert ov["workspace"]["enabled"] is True
    assert any(s["id"] == "temp" for s in ov["sources"])

    temp_ls = owner.get(f"/api/connected/{project_id}/files", params={"root": "temp"}, headers=headers)
    assert temp_ls.status_code == 200
    assert any(e["name"] == "poses" for e in temp_ls.json()["entries"])

    traversal = owner.post(
        f"/api/connected/{project_id}/workspace/capture",
        json={"source_id": "temp", "rel_path": "../outside_secret.txt"},
        headers=headers,
    )
    assert traversal.status_code in {404, 422}

    # Paired mobile device is strictly blocked from mutating /workspace/capture and temp files
    phone = TestClient(mobile_app, base_url="https://bb.example.test")
    pairing = owner.post("/api/mobile-device/pairings", json={"label": "Phone"}, headers=headers).json()
    code = pairing["url"].split("#", 1)[1]
    assert phone.post("/pair", json={"code": code}, headers={"Origin": "https://bb.example.test"}).status_code == 204
    verif = phone.get("/pair/status").json()["verification"]
    devices = owner.get("/api/mobile-device/status", headers=headers).json()["devices"]
    dev_id = next(d["id"] for d in devices if d["verification"] == verif)
    assert owner.post(f"/api/mobile-device/{dev_id}/approve", headers=headers).status_code == 204

    assert phone.post(
        f"/api/connected/{project_id}/workspace/capture",
        json={"source_id": "temp", "rel_path": "poses/walk_draft.glb"},
        headers={"Origin": "https://bb.example.test"},
    ).status_code == 403
    assert phone.get(f"/api/connected/{project_id}/files", params={"root": "temp"}).status_code == 404


def test_http_mcp_parity_and_discovery_intact(tmp_path):
    db_path, project_id, _, _, _, companion = _make_game_project(tmp_path)
    app = create_app(db_path=db_path)
    client = TestClient(app)
    headers = {"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}

    discovery_srv = mcp_server.build_server(companion, "pilot", discovery_only=True)
    discovery_names = {t.name for t in asyncio.run(discovery_srv.list_tools())}
    assert discovery_names == {
        "agent_entry", "search_capabilities", "describe_capability", "import_asset",
        "list_assets", "start_job", "job_status", "cancel_job", "skill_catalog", "read_skill",
    }

    full_srv = mcp_server.build_server(companion, "agent1", discovery_only=False)
    full_names = {t.name for t in asyncio.run(full_srv.list_tools())}
    assert {"workspace_areas", "workspace_browse", "workspace_search", "workspace_resource", "capture_draft"} <= full_names

    http_search = client.get(
        f"/api/connected/{project_id}/workspace/search",
        params={"q": "hero_avatar.glb"},
        headers=headers,
    ).json()
    mcp_res = asyncio.run(full_srv.call_tool("workspace_search", {"q": "hero_avatar.glb"}))
    if hasattr(mcp_res, "content"):
        blocks = mcp_res.content
    elif isinstance(mcp_res, tuple):
        blocks = mcp_res[0]
    else:
        blocks = mcp_res
    raw_text = blocks[0].text
    mcp_search = json.loads(raw_text)

    assert http_search["items"][0]["id"] == mcp_search["items"][0]["id"]
    assert http_search["items"][0]["revision"] == mcp_search["items"][0]["revision"]
    assert http_search["items"][0]["stage"] == mcp_search["items"][0]["stage"]
    assert http_search["items"][0]["areas"] == mcp_search["items"][0]["areas"]
