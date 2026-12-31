"""V-116, V-204: the executor that runs ComfyUI schemes, the person's own or the ones that come with BuildBible (3D models
from a picture, textures).

A fake ComfyUI on a local port keeps a scheme in its user files, takes the upload and the prompt, answers the
history and serves the files: the test sees exactly the prompt that would reach the real server.
"""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from PIL import Image

from buildbible.extensions.comfy_workflow import executor, ui_graph
from buildbible.extensions.image_services import gemini
from buildbible.onboarding import engines, pipelines

# what the fake ComfyUI's /object_info says of the nodes of the scheme below
INFO = {
    "LoadImage": {"input": {"required": {"image": [["a.png", "b.png"], {"image_upload": True}]}}},
    "PrimitiveBoolean": {"input": {"required": {"value": ["BOOLEAN", {"default": False}]}}},
    "PrimitiveString": {"input": {"required": {"value": ["STRING", {"default": ""}]}}},
    "Shape": {"input": {"required": {"image": ["IMAGE"], "trellis": ["BOOLEAN"], "steps": ["INT", {"default": 9}]}}},
    "KSampler": {"input": {"required": {"shape": ["SHAPE"], "seed": ["INT"], "steps": ["INT"]}}},
    "Clean": {"input": {"required": {"mesh": ["MESH"]}}},
    "Remesh": {"input": {"required": {"mesh": ["MESH"], "input_res": ["INT"], "final_res": ["INT"]}}},
    "Trim": {"input": {"required": {"mesh": ["MESH"], "blender_path": ["STRING"], "target_tris": ["INT"]}}},
    "Save3DAdvanced": {"input": {"required": {"model_3d": ["FILE_3D"], "filename_prefix": ["STRING"],
                                              "viewport_state": ["LOAD_3D"]}}},
    "Note": {"input": {"required": {"text": ["STRING"]}}},
}


def scheme():
    """An editor scheme: image → shape (generator switch) → sampler → bypassed cleaner → remesh → trim → two saves,
    plus a note nobody needs. Blender's path comes by a link from a string node, as in the owner's schemes."""
    def node(ident, kind, values, inputs=(), outputs=1, mode=0):
        return {"id": ident, "type": kind, "mode": mode, "widgets_values": values,
                "inputs": [dict(p) for p in inputs], "outputs": [{"name": "out"}] * outputs}
    nodes = [
        node(122, "LoadImage", ["old.png", "image"]),
        node(316, "PrimitiveBoolean", [False]),
        node(324, "PrimitiveString", ["C:/old/blender.exe"]),
        node(10, "Shape", [False, 12], [{"name": "image", "link": 1}, {"name": "trellis", "link": 2, "widget": {"name": "trellis"}}]),
        node(3, "KSampler", [56, "randomize", 20], [{"name": "shape", "link": 3}]),
        node(20, "Clean", [], [{"name": "mesh", "link": 4}], mode=4),
        node(30, "Remesh", [1024, 1024], [{"name": "mesh", "link": 5}]),
        node(335, "Trim", ["C:/old/blender.exe", 30000], [{"name": "mesh", "link": 6}, {"name": "blender_path", "link": 7,
                                                                  "widget": {"name": "blender_path"}}]),
        node(334, "Save3DAdvanced", ["3d/high", {"camera": 1}], [{"name": "model_3d", "link": 8}]),
        node(343, "Save3DAdvanced", ["3d/low", {"camera": 1}], [{"name": "model_3d", "link": 9}]),
        node(99, "Note", ["just a note"]),
    ]
    links = [[1, 122, 0, 10, 0, "IMAGE"], [2, 316, 0, 10, 1, "BOOLEAN"], [3, 10, 0, 3, 0, "SHAPE"],
             [4, 3, 0, 20, 0, "MESH"], [5, 20, 0, 30, 0, "MESH"], [6, 30, 0, 335, 0, "MESH"],
             [7, 324, 0, 335, 1, "STRING"], [8, 30, 0, 334, 0, "MESH"], [9, 335, 0, 343, 0, "MESH"]]
    return {"nodes": nodes, "links": links}


ENGINE = {
    "id": "test-3d", "title": "Тест 3D", "slot": "image-to-model", "executor": "comfy-ui-workflow",
    "runtime": "test-3d",
    "body": {
        "workflow": "workflows/3D/3 — модель.json", "defaults": {"comfy_url": "", "generator": "pixal3d",
                                                                 "quality": "standard"},
        "required": ["comfy_url"], "programs": {"blender": "blender"}, "free_after": True,
        "inputs": [{"node": 122, "name": "image", "value": "{{image}}"},
                   {"node": 324, "name": "value", "value": "{{blender}}"},
                   {"node": 335, "name": "target_tris", "value": "{{faces}}"},
                   {"node": 334, "name": "filename_prefix", "value": "{{prefix}}_high"},
                   {"node": 343, "name": "filename_prefix", "value": "{{prefix}}_low"}],
        "choices": {"generator": {"node": 316, "name": "value", "values": {"pixal3d": False, "trellis2": True}}},
        "seeds": [3],
        "presets": [{"setting": "quality", "class_type": "Remesh",
                     "values": {"draft": {"input_res": 512, "final_res": 512},
                                "standard": {"input_res": 768, "final_res": 768}}}],
        "outputs": {"model": 343, "high_poly": 334},
    },
}


class FakeComfy:
    def __init__(self, status="success"):
        self.status, self.has_scheme = status, True
        self.prompts, self.calls, self.files = [], [], {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = urlsplit(self.path)
                fake.calls.append(("GET", unquote(path.path)))
                if path.path == "/system_stats":
                    return self._send({})
                if path.path == "/object_info":
                    return self._send(INFO)
                if path.path.startswith("/api/userdata/"):
                    assert "/" not in path.path[len("/api/userdata/"):], "the scheme's path goes as one segment"
                    return self._send(scheme()) if fake.has_scheme else self.send_error(404)
                if path.path == "/queue":
                    return self._send({"queue_running": [], "queue_pending": []})
                if path.path.startswith("/history/"):
                    outputs = {"343": {"3d": [{"filename": "3d/bb_low_00001_.glb", "subfolder": "", "type": "output"}]},
                               "334": {"3d": [{"filename": "bb_high_00001_.glb", "subfolder": "3d", "type": "output"}]}}
                    messages = ([["execution_interrupted", {"node_type": "UltraTexSampler"}]]
                                if fake.status == "interrupted" else
                                [["execution_error", {"exception_message": "CUDA out of memory"}]])
                    return self._send({"p1": {"status": {"status_str": fake.status, "messages": messages},
                                              "outputs": outputs}})
                if path.path == "/view":
                    query = parse_qs(path.query)
                    fake.files[query["filename"][0]] = query["subfolder"][0]
                    return self._send(b"glTF" + query["filename"][0].encode(), "application/octet-stream")
                self.send_error(404)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.calls.append(("POST", self.path))
                if self.path == "/upload/image":
                    return self._send({"name": "bb-123.png", "subfolder": ""})
                if self.path == "/prompt":
                    fake.prompts.append(json.loads(body)["prompt"])
                    return self._send({"prompt_id": "p1"})
                if self.path in ("/free", "/queue", "/interrupt"):
                    return self._send({})
                self.send_error(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture()
def comfy():
    fake = FakeComfy()
    yield fake
    fake.close()


@pytest.fixture()
def engine():
    return engines.parse_engine(json.loads(json.dumps(ENGINE)))


@pytest.fixture()
def blender(tmp_path):
    exe = tmp_path / "blender.exe"
    exe.write_bytes(b"")
    return exe


def test_editor_scheme_becomes_an_api_prompt():
    prompt = ui_graph.api_prompt(scheme(), INFO, [343, 334])
    assert "99" not in prompt  # a node no output needs is not sent
    assert "20" not in prompt and prompt["30"]["inputs"]["mesh"] == ["3", 0]  # a bypassed node passes its input on
    assert prompt["3"]["inputs"] == {"shape": ["10", 0], "seed": 56, "steps": 20}  # «randomize» is not an input
    assert prompt["10"]["inputs"] == {"image": ["122", 0], "trellis": ["316", 0], "steps": 12}
    assert prompt["335"]["inputs"]["blender_path"] == ["324", 0]
    assert prompt["334"]["inputs"]["viewport_state"]["camera_info"]["fov"] == 35  # the browser's leftover replaced


def test_unknown_node_or_disabled_node_is_named():
    with pytest.raises(ValueError, match="не знает узла Note"):
        ui_graph.api_prompt(scheme(), {k: v for k, v in INFO.items() if k != "Note"}, [99])
    broken = scheme()
    broken["nodes"][4]["mode"] = 2
    with pytest.raises(ValueError, match="узел 3 отключён"):
        ui_graph.api_prompt(broken, INFO, [343])


def test_job_values_go_into_named_inputs(engine):
    runtime = engines.merged_settings(engine, {"generator": "trellis2", "quality": "draft"})
    known = {"image": "bb-1.png", "blender": "D:/b/blender.exe", "faces": 4000, "seed": 7, "prefix": "3d/bb_x"}
    prompt = ui_graph.prepare(engine, runtime, scheme(), known, INFO)
    assert prompt["122"]["inputs"]["image"] == "bb-1.png"
    assert prompt["324"]["inputs"]["value"] == "D:/b/blender.exe"
    assert prompt["316"]["inputs"]["value"] is True
    assert prompt["3"]["inputs"]["seed"] == 7
    assert prompt["335"]["inputs"]["target_tris"] == 4000
    assert prompt["30"]["inputs"]["input_res"] == 512 and prompt["30"]["inputs"]["final_res"] == 512
    assert prompt["343"]["inputs"]["filename_prefix"] == "3d/bb_x_low"


def test_changed_scheme_and_wrong_setting_are_refused(engine):
    known = {"image": "a", "blender": "b", "faces": 1, "seed": 1, "prefix": "p"}
    with pytest.raises(ValueError, match="pixal3d, trellis2"):
        ui_graph.prepare(engine, {**engines.merged_settings(engine, {}), "generator": "hunyuan"}, scheme(), known, INFO)
    linked = json.loads(json.dumps(ENGINE))
    linked["body"]["inputs"].append({"node": 335, "name": "blender_path", "value": "x"})
    with pytest.raises(ValueError, match="подключён связью"):
        ui_graph.prepare(engines.parse_engine(linked), engines.merged_settings(engine, {}), scheme(), known, INFO)
    gone = json.loads(json.dumps(ENGINE))
    gone["body"]["inputs"].append({"node": 777, "name": "value", "value": "x"})
    with pytest.raises(ValueError, match="нет узла 777"):
        ui_graph.prepare(engines.parse_engine(gone), engines.merged_settings(engine, {}), scheme(), known, INFO)


def test_run_sends_the_scheme_and_brings_both_models(comfy, engine, blender, tmp_path):
    image = tmp_path / "cat.png"
    image.write_bytes(b"\x89PNG fake")
    out = tmp_path / "out"
    out.mkdir()
    produced = ui_graph.run(engine, {"comfy_url": comfy.url, "blender": str(blender)}, {"image": image},
                            {"faces": 3000, "texture": True, "seed": 11}, out)
    assert produced["model"].read_bytes().startswith(b"glTF") and produced["model"].suffix == ".glb"
    assert produced["high_poly"].read_bytes().startswith(b"glTF")
    assert ui_graph._megabytes(produced["model"]) == "0,0 МБ"
    assert comfy.files == {"bb_low_00001_.glb": "3d", "bb_high_00001_.glb": "3d"}  # «3d/name» split into folder
    sent = comfy.prompts[0]
    assert sent["122"]["inputs"]["image"] == "bb-123.png"
    assert sent["324"]["inputs"]["value"] == str(blender)
    assert sent["335"]["inputs"]["target_tris"] == 3000 and sent["3"]["inputs"]["seed"] == 11
    assert sent["334"]["inputs"]["filename_prefix"].startswith("3d/bb_test-3d_")
    assert ("GET", "/api/userdata/workflows/3D/3 — модель.json") in comfy.calls
    assert ("POST", "/free") in comfy.calls
    assert json.loads((out / "prompt.json").read_text(encoding="utf-8")) == sent


@pytest.mark.parametrize("status, why", [("error", "CUDA out of memory"), ("interrupted", "прервал задание на узле UltraTexSampler")])
def test_failed_scheme_says_why(engine, blender, tmp_path, status, why):
    fake = FakeComfy(status=status)
    try:
        image = tmp_path / "cat.png"
        image.write_bytes(b"png")
        with pytest.raises(ValueError, match=why):
            ui_graph.run(engine, {"comfy_url": fake.url, "blender": str(blender)}, {"image": image},
                         {"faces": 3000, "seed": 1}, tmp_path)
    finally:
        fake.close()


def test_missing_blender_is_a_problem_with_the_fix(engine, tmp_path):
    why = ui_graph.problem(engine, {"comfy_url": "http://x", "blender": str(tmp_path / "nope.exe")})
    assert "не найдена программа blender" in why and "buildbible runtime set test-3d blender=" in why


def test_slot_keeps_the_extra_output_of_an_engine(tmp_path, monkeypatch):
    slot = engines.parse_slot({"id": "t-extra", "title": "T", "inputs": ["image"], "outputs": ["model"],
                               "extra_outputs": ["high_poly"]})
    monkeypatch.setitem(engines.SLOTS, slot.id, slot)
    monkeypatch.setitem(engines.ENGINES, "t-eng", engines.Engine("t-eng", "T", slot.id, "t-exec"))

    def run(engine, settings, inputs, params, out):
        return {"model": out / "m.glb", "high_poly": out / "h.glb", "junk": out / "j"}
    monkeypatch.setitem(engines.EXECUTORS, "t-exec", engines.Executor("t-exec", run, lambda e, s: None))
    model = engines.params_model(slot, [engines.ENGINES["t-eng"]])
    produced = engines._runner(slot.id)({}, model(engine="t-eng"), tmp_path)
    assert set(produced) == {"model", "high_poly"}


def test_an_engine_is_shown_the_part_of_the_picture_it_is_asked_for(tmp_path, monkeypatch):
    slot = engines.parse_slot({"id": "t-part", "title": "T", "inputs": ["image"], "outputs": ["picture"], "params": {"part": {"type": "string", "default": ""}}})
    monkeypatch.setitem(engines.SLOTS, slot.id, slot)
    monkeypatch.setitem(engines.ENGINES, "t-eng", engines.Engine("t-eng", "T", slot.id, "t-exec"))
    seen = []

    def run(engine, settings, inputs, params, out):
        with Image.open(inputs["image"]) as shown:
            seen.append((shown.size, shown.convert("RGB").getpixel((shown.width // 2, shown.height // 2)), "part" in params))
        return {"picture": inputs["image"]}
    monkeypatch.setitem(engines.EXECUTORS, "t-exec", engines.Executor("t-exec", run, lambda e, s: None))
    whole, out = tmp_path / "whole.png", tmp_path / "out"
    out.mkdir()
    made = Image.new("RGB", (400, 200), (0, 0, 255))
    made.paste((255, 0, 0), (100, 0, 200, 100))
    made.save(whole)
    model, start = engines.params_model(slot, [engines.ENGINES["t-eng"]]), engines._runner(slot.id)
    for part in ("", "0.25 0 0.5 0.5"):
        start({"image": whole}, model(engine="t-eng", part=part), out)
    # a small part is made larger: an engine reads a reference by its points
    assert seen == [((400, 200), (0, 0, 255), False), ((engines.PART_LEAST, engines.PART_LEAST), (255, 0, 0), False)]
    assert not list(out.iterdir()) and Image.open(whole).size == (400, 200), "the cut piece goes, the picture stays as it was"
    # a narrow strip does not become a picture of a million points a side, and of a few points there is nothing to look at
    start({"image": whole}, model(engine="t-eng", part="0 0 0.1 1"), out)
    assert seen[-1][0] == (410, engines.PART_MOST)
    with pytest.raises(ValueError, match="слишком мала: 4×200"):
        start({"image": whole}, model(engine="t-eng", part="0 0 0.01 1"), out)
    for wrong in ("0 0 1", "0.5 0 0.2 1", "0 0 1 1.2", "слева"):
        with pytest.raises(ValueError, match="Часть картинки"):
            start({"image": whole}, model(engine="t-eng", part=wrong), out)


def test_real_engines_read_the_owners_schemes():
    pipelines.register_pack(executor.PACK)
    pipelines.register_pack(gemini.PACK)
    found = {e.id: e for e in engines.engines_of("image-to-model")}
    assert {"comfy-3d-game", "comfy-3d-solid", "comfy-3d-solid-2k"} <= set(found)
    assert "high_poly" in engines.SLOTS["image-to-model"].extra_outputs
    for ident in ("comfy-3d-game", "comfy-3d-solid", "comfy-3d-solid-2k"):
        body = found[ident].body
        assert body["workflow"].startswith("workflows/") and "model" in body["outputs"]
        assert found[ident].executor == ui_graph.KIND
        assert set(body["views"]["inputs"]) == set(engines.SLOTS["image-to-model"].optional) and body["defaults"][body["views"]["weights"]["setting"]]
    assert set(engines.SLOTS["image-to-model"].optional) <= set(found["tripo-api"].body["idle"])
    # the free local model for a game is offered first, the paid service last
    model = engines.params_model(engines.SLOTS["image-to-model"], engines.engines_of("image-to-model"))
    assert model.model_fields["engine"].default == "comfy-3d-game"


# ---- several sides of one thing ----

SIDES = {"image_left": "left", "image_back": "back", "image_right": "right"}


def sided(told_weights=("one.safetensors", "sub\\\\many.safetensors")):
    """The scheme above with the picture prepared as in the owner's ones: the ground taken away, the figure cut out and laid in a square; the
    way of the picture parts and meets again. And what ComfyUI says of the nodes."""
    made = scheme()
    made["nodes"] = [n for n in made["nodes"] if n["id"] not in (10, 316)] + [
        {"id": 319, "type": "UNETLoader", "widgets_values": ["one.safetensors"], "inputs": [], "outputs": [{}]},
        {"id": 193, "type": "GroundModel", "widgets_values": [], "inputs": [], "outputs": [{}]},
        {"id": 192, "type": "NoGround", "widgets_values": [], "inputs": [{"name": "model", "link": 21}, {"name": "image", "link": 22}], "outputs": [{}]},
        {"id": 312, "type": "Crop", "widgets_values": [1.1], "inputs": [{"name": "images", "link": 23}, {"name": "masks", "link": 24}], "outputs": [{}]},
        {"id": 298, "type": "OneSide", "widgets_values": [49.0], "inputs": [{"name": "eye", "link": 25}, {"name": "image", "link": 26}], "outputs": [{}, {}]},
        {"id": 10, "type": "Shape", "widgets_values": [], "inputs": [{"name": "model", "link": 27}, {"name": "look", "link": 28}], "outputs": [{}]}]
    made["links"] = [link for link in made["links"] if link[0] not in (1, 2)] + [
        [21, 193, 0, 192, 0, "BG"], [22, 122, 0, 192, 1, "IMAGE"], [23, 122, 0, 312, 0, "IMAGE"], [24, 192, 0, 312, 1, "MASK"], [25, 193, 0, 298, 0, "EYE"],
        [26, 312, 0, 298, 1, "IMAGE"], [27, 319, 0, 10, 0, "MODEL"], [28, 298, 0, 10, 1, "COND"]]
    info = {**INFO, "UNETLoader": {"input": {"required": {"unet_name": [list(told_weights)]}}}, "GroundModel": {"input": {"required": {}}},
            "NoGround": {"input": {"required": {"model": ["BG"], "image": ["IMAGE"]}}},
            "Crop": {"input": {"required": {"images": ["IMAGE"], "masks": ["MASK"], "pad_factor": ["FLOAT"]}}},
            "OneSide": {"input": {"required": {"eye": ["EYE"], "image": ["IMAGE"], "fov": ["FLOAT"]}}},
            "ManySides": {"input": {"required": {"eye": ["EYE"], "fov": ["FLOAT"]}}},
            "Shape": {"input": {"required": {"model": ["MODEL"], "look": ["COND"]}}}}
    body = json.loads(json.dumps(ENGINE["body"]))
    body["choices"] = {}
    body["defaults"]["views_model"] = "many.safetensors"
    body["views"] = {"from": 122, "at": 298, "input": "image", "class_type": "ManySides", "front": "front", "inputs": SIDES, "keep": ["eye"], "set": {"fov": 20.0},
                     "pad": {"node": 312, "name": "pad_factor"}, "unless": {"generator": "trellis2"},
                     "weights": {"node": 319, "loader": "UNETLoader", "name": "unet_name", "setting": "views_model"}}
    return made, info, {**ENGINE, "body": body}


def _figure(path, wide):
    """A thing 200 high and so wide on an even ground."""
    picture = Image.new("RGB", (400, 260), (235, 235, 235))
    picture.paste((40, 60, 150), (200 - wide // 2, 30, 200 + wide // 2, 230))
    picture.save(path)
    return path


@pytest.fixture()
def many(monkeypatch, tmp_path, blender):
    """A ComfyUI with such a scheme; ``start(names, **settings)`` makes a model from the front and these sides."""
    made, info, told = sided()
    monkeypatch.setattr(ui_graph, "_ASKED", {})
    monkeypatch.setitem(globals(), "scheme", lambda: made)
    monkeypatch.setitem(globals(), "INFO", info)
    fake = FakeComfy()
    engine, said = engines.parse_engine(json.loads(json.dumps(told))), []
    monkeypatch.setattr(ui_graph.jobs, "report_progress", lambda done, words, **_: said.append(words))
    files = {"image": _figure(tmp_path / "front.png", 300), **{name: _figure(tmp_path / f"{name}.png", 90) for name in SIDES}}

    def start(names, **settings):
        out = tmp_path / f"out{len(fake.prompts)}"
        out.mkdir()
        ui_graph.run(engine, {"comfy_url": fake.url, "blender": str(blender), **settings}, {n: files[n] for n in ("image", *names)}, {"faces": 3000, "seed": 1}, out)
        return fake.prompts[-1], said[-1]
    yield start, fake, engine, info
    fake.close()


def test_other_sides_go_the_way_of_the_front_picture(many):
    start, fake, _, _ = many
    sent, said = start(["image_left", "image_back"])
    look = sent["298"]
    assert look["class_type"] == "ManySides" and look["inputs"]["fov"] == 20.0 and look["inputs"]["eye"] == ["193", 0]
    assert set(look["inputs"]) == {"eye", "fov", "front", "left", "back"}, "the side that was not brought is not made up"
    assert look["inputs"]["front"] == ["312", 0] and sent["319"]["inputs"]["unet_name"].endswith("many.safetensors")
    crops = {side: sent[look["inputs"][side][0]] for side in ("front", "left", "back")}
    for side in ("left", "back"):
        crop = crops[side]
        ground = sent[crop["inputs"]["masks"][0]]
        assert crop["class_type"] == "Crop" and ground["class_type"] == "NoGround" and ground["inputs"]["model"] == ["193", 0], "what the picture does not pass is shared"
        assert crop["inputs"]["images"] == ground["inputs"]["image"], "both ways lead from one picture"
        assert sent[crop["inputs"]["images"][0]]["class_type"] == "LoadImage" and crop["inputs"]["images"][0] != "122"
    # the front is 300 wide and 200 high, the sides 90 wide: in one scale the square round a side is as large as the one round the front
    assert crops["front"]["inputs"]["pad_factor"] == 1.1 and abs(crops["left"]["inputs"]["pad_factor"] - 1.1 * 1.5) < 0.03
    assert said.endswith("сделано по 3 видам") and sum(call == ("POST", "/upload/image") for call in fake.calls) == 3


def test_a_model_of_one_picture_goes_as_before(many):
    start, _, _, _ = many
    sent, said = start([])
    assert sent["298"]["class_type"] == "OneSide" and sent["319"]["inputs"]["unet_name"] == "one.safetensors" and "вид" not in said


@pytest.mark.parametrize("settings, gone, why", [({"views_model": "other.safetensors"}, None, "нет файла весов other.safetensors"), ({"generator": "trellis2"}, None, "генератор trellis2"),
                                                 ({"views_model": ""}, "UNETLoader", "нет файла весов"), ({}, "ManySides", "не знает узла ManySides")])
def test_without_the_means_the_model_is_made_of_one_picture_and_says_so(many, settings, gone, why):
    start, fake, engine, info = many
    if gone == "ManySides":
        del info[gone]
    elif gone:
        info[gone]["input"]["required"]["unet_name"] = [["one.safetensors"]]
    sent, said = start(["image_left"], **settings)
    assert sent["298"]["class_type"] == "OneSide" and sum(call == ("POST", "/upload/image") for call in fake.calls) == 1, "a picture nobody reads is not sent"
    assert "сделано по одной картинке" in said and why in said


def test_an_engine_tells_beforehand_which_pictures_it_cannot_read(many, monkeypatch):
    _, fake, engine, info = many
    monkeypatch.setattr(ui_graph, "_of_node", lambda base, name: {"ok": base == fake.url, **({name: info[name]} if name in info else {})})
    assert ui_graph.blind(engine, {"comfy_url": fake.url}) == {}
    assert set(ui_graph.blind(engine, {"comfy_url": fake.url, "views_model": "no.safetensors"})) == set(SIDES)
    assert ui_graph.blind(engine, {"comfy_url": "http://127.0.0.1:1", "views_model": "no.safetensors"}) == {}, "a ComfyUI that is off is asked when it works"
    assert ui_graph.blind(engine, {"comfy_url": "http://127.0.0.1:1", "generator": "trellis2"}), "this is known without it"
    # and the slot joins it with what the engine never reads
    slot = engines.parse_slot({"id": "t-sides", "title": "T", "inputs": ["image"], "optional": ["image_left", "motion"], "outputs": ["model"]})
    engine.slot, engine.id, engine.body["idle"] = slot.id, "t-many", ["motion"]
    monkeypatch.setitem(engines.SLOTS, slot.id, slot)
    monkeypatch.setitem(engines.ENGINES, engine.id, engine)
    monkeypatch.setitem(engines.EXECUTORS, engine.executor, ui_graph.EXECUTOR)
    monkeypatch.setattr(engines, "settings", lambda e, state=None: {"comfy_url": fake.url, "views_model": "no.safetensors"})
    assert engines.unread(slot.id) == {"motion": "", "image_left": "в ComfyUI нет файла весов no.safetensors"}
    assert engines.unread("no-such-slot") == {}


def test_a_picture_an_engine_never_reads_is_refused_not_lost(tmp_path, monkeypatch):
    slot = engines.parse_slot({"id": "t-idle", "title": "T", "inputs": ["image"], "optional": ["image_left"], "outputs": ["model"], "labels": {"image_left": "вид слева"}})
    monkeypatch.setitem(engines.SLOTS, slot.id, slot)
    monkeypatch.setitem(engines.ENGINES, "t-eng", engines.Engine("t-eng", "Один вид", slot.id, "t-exec", body={"idle": ["image_left"]}))
    monkeypatch.setitem(engines.EXECUTORS, "t-exec", engines.Executor("t-exec", lambda e, s, i, p, out: {"model": out / "m.glb"}, lambda e, s: None))
    start, form = engines._runner(slot.id), engines.params_model(slot, [engines.ENGINES["t-eng"]])(engine="t-eng")
    assert start({"image": tmp_path / "a.png"}, form, tmp_path)["model"].name == "m.glb"
    with pytest.raises(ValueError, match="Один вид не берёт: вид слева"):
        start({"image": tmp_path / "a.png", "image_left": tmp_path / "b.png"}, form, tmp_path)


ULTRATEX = {
    "id": "test-tex", "title": "Тест текстур", "slot": "model-texture-from-image", "executor": "comfy-ui-workflow",
    "body": {"workflow": "workflows/3D/3 — модель.json", "defaults": {"comfy_url": ""}, "required": ["comfy_url"],
             "checks": {"model": "single-uv"},
             "inputs": [{"node": 122, "name": "image", "value": "{{image}}"},
                        {"node": 343, "name": "filename_prefix", "value": "{{prefix}}"}],
             "outputs": {"preview": 343}, "siblings": {"basecolor": [343, "_albedo.png"], "orm": [343, "_orm.png"]}},
}


def test_textures_bring_the_maps_written_next_to_the_model(comfy, tmp_path):
    from test_glb_check import TWO, glb

    model = glb(tmp_path / "cat.glb", TWO)
    image = tmp_path / "look.png"
    image.write_bytes(b"png")
    out = tmp_path / "out"
    out.mkdir()
    produced = ui_graph.run(engines.parse_engine(json.loads(json.dumps(ULTRATEX))), {"comfy_url": comfy.url},
                            {"model": model, "image": image}, {"seed": 3}, out)
    assert set(produced) == {"preview", "basecolor", "orm"}
    assert comfy.files == {"bb_low_00001_.glb": "3d", "bb_low_00001__albedo.png": "3d", "bb_low_00001__orm.png": "3d"}
    assert produced["basecolor"].name == "basecolor.png"
    assert json.loads((out / "checks.json").read_text(encoding="utf-8"))["model"]["triangles"] == 2
    assert [c for c in comfy.calls if c == ("POST", "/upload/image")] == [("POST", "/upload/image")] * 2


def test_unfit_model_is_refused_before_comfyui_is_asked(comfy, tmp_path):
    from test_glb_check import glb

    model = glb(tmp_path / "rig.glb", [(0, 0), (0.5, 0), (0, 0.5)], skin=True)
    image = tmp_path / "look.png"
    image.write_bytes(b"png")
    with pytest.raises(ValueError, match="ригом"):
        ui_graph.run(engines.parse_engine(json.loads(json.dumps(ULTRATEX))), {"comfy_url": comfy.url},
                     {"model": model, "image": image}, {"seed": 3}, tmp_path)
    assert comfy.calls == []


def test_real_ultratex_engines_are_described():
    pipelines.register_pack(executor.PACK)
    found = {e.id: e for e in engines.engines_of("model-texture-from-image")}
    assert set(found) == {"ultratex-6", "ultratex-10"}
    for engine in found.values():
        assert engine.body["checks"] == {"model": "single-uv"}
        assert set(engine.body["siblings"]) == {"basecolor", "orm"}
    assert engines.SLOTS["model-texture-from-image"].inputs == ["model", "image"]


# ---- the schemes that come with BuildBible ----

SHIPPED = {"comfy-3d-solid", "comfy-3d-solid-2k", "comfy-3d-game", "ultratex-6", "ultratex-10"}


def _shipped_engines():
    pipelines.register_pack(executor.PACK)
    return {e.id: e for e in engines.ENGINES.values() if e.executor == ui_graph.KIND and e.id in SHIPPED}


def test_a_comfyui_without_the_scheme_runs_the_one_from_the_pack(comfy, blender, tmp_path):
    (tmp_path / "pack").mkdir()
    (tmp_path / "pack" / "ours.json").write_text(json.dumps(scheme()), encoding="utf-8")
    told = json.loads(json.dumps(ENGINE))
    told["body"].update(scheme="ours.json", scheme_set=[{"node": 10, "name": "steps", "value": 33}])
    engine = engines.parse_engine(told, tmp_path / "pack")
    image = tmp_path / "cat.png"
    image.write_bytes(b"png")

    def steps():
        ui_graph.run(engine, {"comfy_url": comfy.url, "blender": str(blender)}, {"image": image}, {"faces": 3000, "seed": 1}, tmp_path)
        return comfy.prompts[-1]["10"]["inputs"]["steps"]
    assert steps() == 12, "the person's own scheme goes first, as he saved it"
    comfy.has_scheme = False
    assert steps() == 33, "the copy goes with the engine's changes"
    del engine.body["scheme"]
    with pytest.raises(ValueError, match="404"):
        steps()


def test_a_comfyui_that_is_off_is_not_taken_for_one_without_a_scheme(tmp_path):
    engine = _shipped_engines()["comfy-3d-game"]
    with pytest.raises(ValueError, match="Нет связи"):
        ui_graph.scheme_of(engine, "http://127.0.0.1:1")


def test_lost_extensions_are_named_all_at_once_with_their_pages():
    known = ui_graph._sources()["extensions"]
    said = ui_graph._lacking_nodes([known[0]["nodes"][0], known[1]["nodes"][0], "SomethingNew"])
    assert known[0]["title"] in said and known[0]["source"] in said and known[1]["source"] in said
    assert "не знает узла SomethingNew" in said and "обновите ComfyUI" in said


def test_files_of_weights_are_found_in_any_folder_or_named_with_their_page():
    info = {"Load": {"input": {"required": {"name": [["sub\\one.safetensors", "two.pt"]], "note": ["STRING"]}}},
            "New": {"input": {"required": {"name": ["COMBO", {"options": []}]}}}}
    prompt = {"1": {"class_type": "Load", "inputs": {"name": "one.safetensors", "note": "not a list.safetensors"}}}
    ui_graph.find_weights(prompt, info)
    assert prompt["1"]["inputs"] == {"name": "sub\\one.safetensors", "note": "not a list.safetensors"}
    known = ui_graph._sources()["weights"][0]
    prompt = {"1": {"class_type": "New", "inputs": {"name": known["file"]}}, "2": {"class_type": "Load", "inputs": {"name": "mine.ckpt"}}}
    with pytest.raises(ValueError) as why:
        ui_graph.find_weights(prompt, info)
    assert f"{known['file']} → models/{known['folder']} ({known['source']}" in str(why.value) and "mine.ckpt" in str(why.value)


def test_every_shipped_scheme_fits_its_engine_and_has_its_papers():
    folder, told = executor.PACK / "schemes", ui_graph._sources()
    papers = {one["file"]: one for one in told["schemes"]}
    assert set(papers) == {p.name for p in folder.glob("*.json")} - {"sources.json"}
    license_text = (folder / "LICENSE.txt").read_text(encoding="utf-8")
    assert "MIT License" in license_text and "PixelArtistry" in license_text and "Comfy Org" in license_text
    for name, one in papers.items():
        raw = (folder / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == one["sha256"], f"{name}: the author's file is changed; changes go to scheme_set"
        assert one["license"] == "MIT" and len(one["commit"]) == 40 and one["source"].startswith("https://")
    extensions = {cls for one in told["extensions"] for cls in one["nodes"]}
    files = {one["file"] for one in told["weights"]}
    used = {"extensions": set(), "files": set()}
    for engine in _shipped_engines().values():
        body, graph = engine.body, executor._graph(engine, "scheme")
        nodes = {n["id"]: n for n in graph["nodes"]}
        named = [e["node"] for e in body["inputs"] + body["scheme_set"]] + body["seeds"] + list(body["outputs"].values())
        assert not [n for n in named if n not in nodes], f"{engine.id}: the engine names a node its scheme has not"
        for node in nodes.values():
            used["extensions"] |= {node["type"]} & extensions
            values = node.get("widgets_values") or []
            used["files"] |= {v for v in values if isinstance(v, str) and v.endswith(ui_graph.WEIGHTS)} if isinstance(values, list) else set()
        # nobody else has the owner's folders, and the person reads the text of the engine
        assert "владельц" not in engine.about and "PixelArtistry" in engine.about
    assert used["extensions"] == extensions, "an extension nobody needs, or one nobody named"
    assert used["files"] <= files and files - used["files"] == {"pixal3d_multiview_int8_convrot.safetensors"}
