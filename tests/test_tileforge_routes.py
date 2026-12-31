from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from buildbible.extensions.tileforge import create_router
from conftest import routes_of


def _client(tmp_path: Path) -> TestClient:
    app = FastAPI()
    app.include_router(create_router(lambda project_id: tmp_path / project_id))
    return TestClient(app)


def test_tileforge_router_is_native_and_has_only_supported_routes(tmp_path: Path) -> None:
    client = _client(tmp_path)
    routes = routes_of(client.app)
    assert ("/tileforge/schema", ("GET",)) in routes
    assert ("/tileforge/recipe", ("GET",)) in routes
    assert ("/tileforge/source", ("GET",)) in routes
    assert ("/tileforge/upload", ("POST",)) in routes
    assert ("/tileforge/render", ("POST",)) in routes
    assert ("/tileforge/save", ("POST",)) in routes
    assert ("/tileforge/build", ("POST",)) in routes
    assert not any("comfy" in path or "genai" in path or "orca" in path for path, _ in routes)


def test_tileforge_reads_bundled_recipe_without_a_project(tmp_path: Path) -> None:
    response = _client(tmp_path).get("/tileforge/recipe", params={"name": "brick_red_wall"})
    assert response.status_code == 200
    assert response.json()["layout"]["type"]


def test_tileforge_rejects_recipe_and_image_path_traversal(tmp_path: Path) -> None:
    client = _client(tmp_path)
    recipe = client.post("/tileforge/save", json={"recipe": {"name": "../escape"}})
    image = client.get("/tileforge/source", params={"src": "../outside.png"})
    unrelated = client.get("/tileforge/source", params={"src": "private/picture.png"})
    raw_source = client.post("/tileforge/render", json={"recipe": {"name": "safe", "source": "private/picture.png"}, "size": 256})
    assert recipe.status_code == 400
    assert image.status_code == 400
    assert unrelated.status_code == 400
    assert raw_source.status_code == 400


def test_tileforge_cannot_save_without_a_companion_project(tmp_path: Path) -> None:
    response = _client(tmp_path).post("/tileforge/save", json={"recipe": {"name": "local"}})
    assert response.status_code == 400


def test_tileforge_render_exchanges_16_bit_height_without_writing_files(tmp_path: Path) -> None:
    from base64 import b64decode
    from io import BytesIO
    from PIL import Image

    client = _client(tmp_path)
    project = tmp_path / "demo"
    project.mkdir()
    recipe = client.get("/tileforge/recipe", params={"name": "brick_red_wall"}).json()
    params = {"project_id": "demo"}
    body = {"recipe": recipe, "size": 256}
    for bits, flags in ((8, {}), (16, {"height_bits": 16})):
        response = client.post("/tileforge/render", params=params, json={**body, **flags})
        assert response.is_success, response.text
        maps = response.json()["maps"]
        assert set(maps) == {"COL", "NRM", "HEIGHT", "AO", "ROUGH"}
        png = b64decode(maps["HEIGHT"].split(",", 1)[1])
        assert png[24] == bits  # IHDR bit depth, independent of Pillow's decoded image mode
        with Image.open(BytesIO(png)) as image:
            assert image.size == (256, 256)
            assert image.getextrema()[1] > image.getextrema()[0]
    invalid = client.post("/tileforge/render", params=params, json={**body, "height_bits": 12})
    assert invalid.status_code == 400
    assert not list(project.iterdir())


def test_tileforge_build_uses_exchanged_height_without_changing_recipe(tmp_path: Path, monkeypatch) -> None:
    from base64 import b64encode
    from io import BytesIO
    import json
    from zipfile import ZipFile

    import numpy as np
    from PIL import Image

    from buildbible.extensions.tileforge.forge import export

    def maps_from_recipe(recipe, size):
        mono = np.zeros((size, size), dtype=np.float32)
        rgb = np.zeros((size, size, 3), dtype=np.float32)
        return {key: rgb if key in {"COL", "NRM"} else mono for key in export.MAPS}

    monkeypatch.setattr(export, "render", maps_from_recipe)
    project = tmp_path / "demo"
    project.mkdir()
    client = _client(tmp_path)
    params = {"project_id": "demo"}
    recipe = client.get("/tileforge/recipe", params={"name": "brick_red_wall"}).json()
    path = "/tileforge/build"
    gray16 = Image.fromarray(np.full((4, 4), 12345, dtype=np.uint16))
    payload = {"recipe": recipe, "size": 512, "height_png": b64encode(export.png_bytes(gray16)).decode()}
    response = client.post(path, params=params, json={**payload, "height_png": "bad!"})
    assert response.status_code == 400
    assert not list(project.iterdir())
    response = client.post(path, params=params, json=payload)
    assert response.is_success, response.text

    output = next((project / "tileforge" / "builds").glob("*/*/recipe.json"))
    assert json.loads(output.read_text(encoding="utf-8")) == recipe
    with ZipFile(next(output.parent.glob("*.zip"))) as archive:
        for tag, value in (("DISP", 12345), ("AO", 0)):
            file = next(name for name in archive.namelist() if f"_{tag}_" in name)
            with Image.open(BytesIO(archive.read(file))) as image:
                assert image.size == (512, 512)
                assert image.getextrema() == (value, value)


def test_duplicate_image_names_remain_usable(tmp_path: Path) -> None:
    from io import BytesIO
    from PIL import Image

    client = _client(tmp_path)
    (tmp_path / "demo").mkdir()
    params = {"project_id": "demo"}
    names = []
    for color in ("red", "blue"):
        data = BytesIO()
        Image.new("RGB", (4, 4), color).save(data, "PNG")
        result = client.post("/tileforge/upload", params={**params, "name": "a" * 70 + ".png"}, content=data.getvalue())
        assert result.is_success
        names.append(result.json()["picture"])
    assert names[0] != names[1]
    for name, rgb in zip(names, ((255, 0, 0), (0, 0, 255))):
        source = client.get("/tileforge/source", params={**params, "src": name})
        assert source.is_success
        assert Image.open(BytesIO(source.content)).getpixel((0, 0)) == rgb
        assert client.post("/tileforge/save", params=params, json={"recipe": {"picture": name}}).is_success
