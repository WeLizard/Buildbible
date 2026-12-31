from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from buildbible.extensions.workbench import review_video_index as vi


def _entry(name: str, data: bytes, modified: float = 10.0) -> dict:
    return {"name": name, "size": len(data), "modified": modified}


def _setup(monkeypatch, tmp_path, product_rows, companion_rows, *, guide=None, verdicts=None):
    product, companion = tmp_path / "product", tmp_path / "companion"
    product.mkdir(); companion.mkdir()
    roots = {"product": product, "companion": companion}
    monkeypatch.setattr(vi.review_guide, "roots", lambda state, pid: roots)
    monkeypatch.setattr(vi.review_board, "_load_verdicts", lambda state, pid: verdicts or {})
    monkeypatch.setattr(vi.review_board, "_load_board_settings", lambda state, pid: {"roots": {}})
    monkeypatch.setattr(vi.review_board, "_load_media_info", lambda state, pid: {})
    monkeypatch.setattr(vi.review_bin, "gone", lambda state, pid: set())
    monkeypatch.setattr(vi.review_files, "listing", lambda *args: {
        "product": {"files": {"video": product_rows}},
        "companion": {"files": {"video": companion_rows}},
    })
    if guide is None:
        guide = SimpleNamespace(stages=["video", "capture", "rig", "game"], tracks=[
            SimpleNamespace(prefix="d", title="Cat", folders=[["art/animation/actor_d"], ["capture/actor_d", "capture/actor_d/d13_front", "capture/actor_d/d13_side"], ["art/characters/actor_d/checks/rig"], ["art/characters/actor_d/checks/rig/game"]]),
            SimpleNamespace(prefix="s", title="Mouse", folders=[["art/animation/actor_s"], ["capture/actor_s"], ["art/characters/actor_s/checks/rig"], ["art/characters/actor_s/checks/rig/game"]]),
        ])
    monkeypatch.setattr(vi.review_guide, "load", lambda product: guide)
    return product, companion


def test_cross_character_evidence_needs_existing_code_and_exact_mapped_stage(monkeypatch, tmp_path):
    prows = {"art/characters/actor_s/checks/rig": [_entry("d19_bucket_blind_mouse_r1_v01.mp4", b"x"), _entry("x19_check.mp4", b"x")],
             "art/characters/actor_s/checks/rig/unknown": [_entry("misc.mp4", b"x")],
             "promo": [_entry("d19_promo.mp4", b"x")], "art/animation/actor_s": [_entry("d19_attempt.mp4", b"x")]}
    _setup(monkeypatch, tmp_path, prows, {})
    rows = [{"code": "d19", "steps": [[], [], [], []]}, {"code": "s21", "steps": [[], [], [], []]}]
    got = vi.index(tmp_path, "p", rows)
    by_name = {r["key"].rsplit("/", 1)[-1]: r for r in got["videos"]}
    assert by_name["d19_bucket_blind_mouse_r1_v01.mp4"]["role"] == "evidence"
    assert by_name["d19_bucket_blind_mouse_r1_v01.mp4"]["character"] == "Mouse"
    assert by_name["x19_check.mp4"]["role"] == "unassigned"
    assert by_name["misc.mp4"]["role"] == "unassigned"
    assert "d19_promo.mp4" not in by_name
    assert by_name["d19_attempt.mp4"]["role"] == "evidence"
    assert got["counts"]["product_total"] - got["counts"]["product_direct"] == got["counts"]["product_unmatched"]


def test_direct_attempts_are_counted_but_not_returned(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {"art/animation/actor_d": [_entry("d19_take.mp4", b"x")]}, {})
    got = vi.index(tmp_path, "p", [{"code": "d19", "steps": [[{"key": "product:art/animation/actor_d/d19_take.mp4"}]]}])
    assert got["videos"] == []
    assert got["counts"]["product_total"] == 1
    assert got["counts"]["product_direct"] == 1
    assert got["counts"]["product_unmatched"] == 0


def test_companion_alias_requires_exact_verified_copy(monkeypatch, tmp_path):
    product, companion = _setup(monkeypatch, tmp_path,
        {"art/animation/actor_d": [_entry("d19_take.mp4", b"same")]},
        {"assets": [{**_entry("d19_take.mp4", b"same"), "copy_of": "product:art/animation/actor_d/d19_take.mp4"}]})
    (product / "art/animation/actor_d").mkdir(parents=True)
    (product / "art/animation/actor_d/d19_take.mp4").write_bytes(b"same")
    (companion / "assets").mkdir()
    (companion / "assets/d19_take.mp4").write_bytes(b"same")
    assert vi._safe_file({"product": product, "companion": companion}, "product:art/animation/actor_d/d19_take.mp4")
    assert vi._safe_file({"product": product, "companion": companion}, "companion:assets/d19_take.mp4")
    assert vi._sha(product / "art/animation/actor_d/d19_take.mp4") == vi._sha(companion / "assets/d19_take.mp4")
    monkeypatch.setattr(vi, "_HASH_CACHE", {})
    got = vi.index(tmp_path, "p", [])
    alias = next(row for row in got["videos"] if row["key"].startswith("companion:"))
    assert alias["role"] == "alias"
    assert alias["canonical"] == "product:art/animation/actor_d/d19_take.mp4"
    (companion / "assets/d19_take.mp4").write_bytes(b"diff")
    monkeypatch.setattr(vi, "_HASH_CACHE", {})
    got = vi.index(tmp_path, "p", [])
    alias = next(row for row in got["videos"] if row["key"].startswith("companion:"))
    assert alias["role"] == "unassigned"


def test_imported_crop_is_only_a_view_when_provenance_hits_capture_folder(monkeypatch, tmp_path):
    _, companion = _setup(monkeypatch, tmp_path, {}, {"assets/revs": [_entry("crop.mp4", b"x")]})
    (companion / "assets/revs").mkdir(parents=True)
    (companion / "assets/revs/crop.mp4").write_bytes(b"x")
    from buildbible.onboarding import jobs
    monkeypatch.setattr(jobs, "copied_from", lambda *_: "product:capture/actor_d/d13_front/_crop/crop.mp4")
    mini_guide = SimpleNamespace(tracks=[SimpleNamespace(prefix="d", title="Cat", folders=[[], ["capture/actor_d/d13_front"]])])
    assert vi._origin_views("companion:assets/revs/crop.mp4", companion, mini_guide) == ("d13", 1, "Cat")
    got = vi.index(tmp_path, "p", [{"code": "d13", "steps": [[], [], [], []]}])
    assert got["videos"][0]["role"] == "view"
    assert got["videos"][0]["code"] == "d13"
    monkeypatch.setattr(jobs, "copied_from", lambda *_: "product:capture/other/_crop/d13/crop.mp4")
    assert vi.index(tmp_path, "p", [{"code": "d13", "steps": [[], [], [], []]}])["videos"][0]["role"] == "unassigned"

def test_crop_file_next_to_mapped_previews(monkeypatch, tmp_path):
    from buildbible.onboarding import jobs
    guide = SimpleNamespace(tracks=[SimpleNamespace(prefix="a", title="Actor", folders=[[], ["capture/previews"]])])
    monkeypatch.setattr(jobs, "copied_from", lambda *_: "product:capture/_crop/a02_side.mp4")
    assert vi._origin_views("companion:assets/test.mp4", tmp_path, guide) == ("a02", 1, "Actor")
