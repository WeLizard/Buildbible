"""The Studio declares its own icon, so browsers do not request a missing /favicon.ico (a 404 on every load)."""
import re

from buildbible.server.app import create_app
from conftest import owner_client


def test_studio_page_links_an_icon_that_is_served(tmp_path):
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    page = client.get("/").text
    link = re.search(r'<link rel="icon" href="([^"]+)"', page)
    assert link, "without a declared icon the browser asks for /favicon.ico and gets 404"
    icon = client.get(link.group(1))
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
    assert "<script" not in icon.text.lower(), "the icon is plain SVG"
