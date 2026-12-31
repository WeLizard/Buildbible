"""A project guest can only open published material after a same-origin login."""
from fastapi.testclient import TestClient

from buildbible.server.household_guest import create_guest_app, hash_guest_password


def test_household_guest_has_only_project_publications(tmp_path):
    (tmp_path / "TASKS.md").write_text("<script>alert(1)</script>", encoding="utf-8")
    (tmp_path / "private.md").write_text("Private project material", encoding="utf-8")
    origin = "https://bb.example.test"
    password = "fixture-only-password"
    guest = TestClient(create_guest_app(snapshot_root=tmp_path, project_id="one-project",
                                       display_name="Project", public_origin=origin,
                                       password_hash=hash_guest_password(password),
                                       signing_key=b"fixture" * 8), base_url=origin)
    page = guest.get("/guest/")
    assert page.headers["referrer-policy"] == "same-origin"
    assert guest.get("/guest/doc/tasks").status_code == 401
    assert guest.post("/guest/login", data={"password": password},
                      headers={"Origin": "https://other.example.test"}).status_code == 403
    login = guest.post("/guest/login", data={"password": password},
                       headers={"Origin": origin}, follow_redirects=False)
    assert login.status_code == 303
    assert all(flag in login.headers["set-cookie"].lower() for flag in ("httponly", "secure", "samesite=strict"))
    tasks = guest.get("/guest/doc/tasks")
    assert tasks.status_code == 200
    assert "&lt;script&gt;" in tasks.text
    assert "<script>" not in tasks.text
    assert guest.get("/guest/doc/private").status_code == 404
    assert guest.get("/api/connected").status_code == 404
    assert guest.post("/guest/logout", headers={"Origin": origin}).status_code == 204
    assert guest.get("/guest/doc/tasks").status_code == 401
