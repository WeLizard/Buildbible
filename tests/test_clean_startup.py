"""Production starts empty; retired demo switches cannot restore bundled projects."""
import pytest

from buildbible.server.app import create_app
from buildbible.server import launcher
from conftest import owner_client, routes_of
from test_core_has_no_product_knowledge import PRODUCT_TERMS


@pytest.fixture(scope="module")
def clean_app(tmp_path_factory):
    return create_app(tmp_path_factory.mktemp("retired-routes") / "clean.db")


def test_old_environment_does_not_seed_projects_and_onboarding_still_works(tmp_path, monkeypatch):
    workspace = tmp_path / "old-demo-workspaces"
    for key, value in {
        "BUILDBIBLE_DEMO": "1",
        "BUILDBIBLE_DEMO_EXTENSIONS": "1",
        "BUILDBIBLE_OLD_PROJECT_ROOT": str(tmp_path / "old-owner-project"),
        "BUILDBIBLE_WORKSPACE_DIR": str(workspace),
        "BUILDBIBLE_STATE_DIR": str(tmp_path / "state"),
    }.items():
        monkeypatch.setenv(key, value)
    db = tmp_path / "state" / "clean.db"
    with owner_client(create_app(db)) as client:
        assert client.get("/api/projects").json() == []
        assert client.get("/api/connected").json() == []
        assert not workspace.exists()

        product = tmp_path / "owner-product"
        product.mkdir()
        queue = product / "TASKS.md"
        queue.write_text("- [ ] **T1 Inspect output.**\n", encoding="utf-8")
        before = queue.read_bytes()
        result = client.post("/api/connected", json={
            "product": str(product), "companion": str(tmp_path / "companion"),
        })
        assert result.status_code == 200, result.text
        project_id = result.json()["project_id"]
        assert client.get(f"/api/connected/{project_id}").status_code == 200
        assert queue.read_bytes() == before
        assert [p.name for p in product.iterdir()] == ["TASKS.md"]

    with owner_client(create_app(db)) as restarted:
        assert [p["id"] for p in restarted.get("/api/projects").json()] == [project_id]
        assert [p["id"] for p in restarted.get("/api/connected").json()] == [project_id]
    assert not workspace.exists()


def test_no_mounted_route_carries_product_vocabulary(clean_app):
    paths = {path for path, _ in routes_of(clean_app)}
    assert "/api/connected" in paths
    leaks = [p for p in paths if PRODUCT_TERMS.search(p)]
    assert not leaks, f"Routes with product vocabulary are mounted: {leaks}"


def test_every_address_says_what_it_takes(clean_app):
    """A form described inside a function is not seen by the server: such an address answers any request with an error."""
    assert "/api/workbench/plugins" in clean_app.openapi()["paths"]


@pytest.mark.parametrize("flag", ["--demo", "--demo-extensions"])
def test_launcher_rejects_removed_demo_flags(monkeypatch, capsys, flag):
    monkeypatch.setattr("sys.argv", ["buildbible-studio", flag, "--no-browser"])
    monkeypatch.setattr(launcher.uvicorn, "run", lambda *a, **k: pytest.fail("server started"))
    monkeypatch.setattr(launcher, "DatabaseManager", lambda: pytest.fail("database opened"))
    with pytest.raises(SystemExit) as error:
        launcher.main()
    assert error.value.code == 2
    assert flag in capsys.readouterr().err


def test_app_rejects_removed_demo_extension_flag(tmp_path):
    with pytest.raises(TypeError, match="enable_domain_extensions"):
        create_app(tmp_path / "clean.db", enable_domain_extensions=True)


def test_the_command_works_as_a_module_too():
    """The folder of scripts is often not in PATH: ``python -m buildbible`` is the way that always is."""
    import subprocess
    import sys
    done = subprocess.run([sys.executable, "-m", "buildbible", "--help"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0 and "buildbible" in done.stdout
