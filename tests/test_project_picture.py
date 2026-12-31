"""The project's picture: BuildBible offers the icons and logos the project already has.

Read-only: the walk never writes into the product, skips service folders and keeps shallow files first.
"""
from buildbible.onboarding import depot
from buildbible.server.app import create_app
from conftest import owner_client

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _put(root, rel, data=PNG):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _content(root):
    return sorted((p.relative_to(root).as_posix(), p.read_bytes()) for p in root.rglob("*") if p.is_file())


def test_icons_and_logos_are_found_shallow_first(tmp_path):
    product = tmp_path / "app"
    _put(product, "assets/deep/more/app_icon.png")
    _put(product, "logo.png")
    _put(product, "icons/main.png")              # a picture in an «icons» folder counts too
    _put(product, "docs/screenshot.png")         # an ordinary picture is not offered
    _put(product, "node_modules/lib/icon.png")   # service folders are skipped
    _put(product, ".hidden/icon.png")
    _put(product, "favicon.ico", b"\0\0\1\0" + b"\0" * 20)
    _put(product, "empty_icon.png", b"")
    before = _content(product)

    paths = [c["path"] for c in depot.icon_candidates(product)]

    assert set(paths[:2]) == {"favicon.ico", "logo.png"}, "the project's own logo lies near the root"
    assert "icons/main.png" in paths and "assets/deep/more/app_icon.png" in paths
    assert not any(p.startswith(("node_modules/", ".hidden/", "docs/")) for p in paths)
    assert "empty_icon.png" not in paths
    assert _content(product) == before, "the product stays clean"


def test_candidates_are_limited_and_missing_folder_is_empty(tmp_path):
    product = tmp_path / "many"
    for i in range(30):
        _put(product, f"art/icon_{i:02}.png")
    assert len(depot.icon_candidates(product, limit=12)) == 12
    assert depot.icon_candidates(tmp_path / "missing") == []


def test_studio_offers_found_pictures_and_serves_them(tmp_path):
    product = tmp_path / "app"
    _put(product, "branding/logo.png")
    _put(product, "favicon.ico", b"\0\0\1\0" + b"\0" * 20)
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    pid = client.post("/api/connected", json={"product": str(product)}).json()["project_id"]

    items = client.get(f"/api/connected/{pid}/icon-candidates").json()["items"]
    assert [i["path"] for i in items] == ["favicon.ico", "branding/logo.png"]
    served = client.get(f"/api/connected/{pid}/file", params={"root": "product", "path": "favicon.ico"})
    assert served.status_code == 200 and served.headers["content-type"] == "image/x-icon"
    assert client.get("/api/connected/nope/icon-candidates").status_code == 404
