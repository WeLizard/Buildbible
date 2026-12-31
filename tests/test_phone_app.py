"""The Studio as an app on a phone's home screen (owner's request 31.12.2026).

Android installs it from the manifest, iPhone from the page's own tags; a phone not linked yet must be able to
read all of that, since an iPhone is put on the home screen from the page that links it."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from buildbible.server.app import create_app
from buildbible.server.mobile_device import PAIR_ASSETS

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"
ORIGIN = "https://bb.example.test"


def _png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def test_manifest_makes_an_installable_app():
    manifest = json.loads((WEB / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] and manifest["start_url"] == "/" and manifest["display"] == "standalone"
    sizes = {}
    for icon in manifest["icons"]:
        path = WEB / icon["src"].removeprefix("/static/")
        assert path.is_file(), icon["src"]
        if icon["type"] == "image/png":
            width, height = _png_size(path)
            assert icon["sizes"] == f"{width}x{height}", icon
            sizes.setdefault(icon.get("purpose", "any"), set()).add(width)
    assert {192, 512} <= sizes["any"]  # what Chrome on Android asks for to offer «Установить»
    assert 512 in sizes["maskable"]  # Android cuts the icon to its own shape


def test_pages_carry_the_home_screen_tags():
    for page in ("index.html", "mobile-pair.html"):
        html = (WEB / page).read_text(encoding="utf-8")
        assert 'viewport-fit=cover' in html, page  # the notch is kept clear by phone-app.css
        assert re.search(r'<link rel="manifest" href="/static/manifest\.json"', html), page
        assert '<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">' in html, page
        assert 'name="apple-mobile-web-app-capable" content="yes"' in html, page
        assert '/static/phone-app.css' in html, page
    assert _png_size(WEB / "apple-touch-icon.png") == (180, 180)
    assert '<script src="/static/phone-app.js"></script>' in (WEB / "index.html").read_text(encoding="utf-8")


def test_a_phone_not_linked_yet_reads_what_installing_needs(tmp_path):
    for asset in PAIR_ASSETS:
        assert (WEB / asset.removeprefix("/static/")).is_file(), asset
    phone = TestClient(create_app(db_path=tmp_path / "bb.db", mobile_origin=ORIGIN, mobile_only=True), base_url=ORIGIN)
    page = phone.get("/pair")
    assert page.status_code == 200
    for asset in re.findall(r'(?:href|src)="(/static/[^"]+)"', page.text):
        assert phone.get(asset).status_code == 200, asset
    assert phone.get("/static/phone-app.js").status_code == 401  # the Studio itself waits for the link
