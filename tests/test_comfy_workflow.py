"""V-85: the ComfyUI graph executor and its engines described by files (FreeVideo, Wan 2.2, Flux 2 Klein).

A fake ComfyUI on a local port takes the upload, the prompt, answers the history and serves the file: the test
sees exactly the graph that would reach the real server.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from buildbible.extensions.comfy_workflow import executor
from buildbible.onboarding import engines, jobs, pipelines, services
from buildbible.onboarding.adopt import adopt_project

MOTION_PACK = Path(executor.__file__).resolve().parents[1] / "motion_studio" / "pack"


class FakeComfy:
    def __init__(self, finish: bool = True, running: str = "p1", result=("bb_00001.mp4", b"ftypmp42-fake"),
                 idle: bool = False):
        self.finish = finish
        self.result, self.idle = result, idle  # the file the graph saves; idle: nothing in the queue after it
        self.running = running  # the prompt ComfyUI is running now (another client's, or this job's "p1")
        self.graphs, self.uploads, self.calls, self.bodies = [], [], [], {}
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
                fake.calls.append(("GET", path.path))
                if path.path == "/system_stats":
                    return self._send({"system": {}})
                if path.path == "/queue":
                    if fake.idle:
                        return self._send({"queue_running": [], "queue_pending": []})
                    return self._send({"queue_running": [[0, fake.running, {}, {}, []]], "queue_pending": []})
                if path.path.startswith("/history/"):
                    if not fake.finish:
                        return self._send({})
                    key = "gifs" if fake.result[0].endswith(".mp4") else "images"
                    return self._send({"p1": {"status": {"status_str": "success"}, "outputs": {
                        "16": {key: [{"filename": fake.result[0], "subfolder": "", "type": "output"}]}}}})
                if path.path == "/view":
                    assert parse_qs(path.query)["filename"] == [fake.result[0]]
                    data = fake.result[1](fake) if callable(fake.result[1]) else fake.result[1]
                    return self._send(data, "application/octet-stream")
                if path.path == "/object_info/UpscaleModelLoader":
                    return self._send({"UpscaleModelLoader": {"input": {"required": {"model_name": [
                        "COMBO", {"options": ["4x-Other.pth", "Faces\\realesr-general-x4v3.pth"]}]}}}})
                if path.path == "/object_info/LoadBackgroundRemovalModel":
                    return self._send({"LoadBackgroundRemovalModel": {"input": {"required": {"bg_removal_name": [["Cut\\birefnet.safetensors"]]}}}})
                self.send_error(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                fake.calls.append(("POST", self.path))
                fake.bodies[self.path] = body
                if self.path == "/upload/image":
                    fake.uploads.append(body)
                    return self._send({"name": "frame.png", "subfolder": "bb"})
                if self.path == "/prompt":
                    fake.graphs.append(json.loads(body)["prompt"])
                    return self._send({"prompt_id": "p1"})
                if self.path in ("/queue", "/interrupt", "/free"):
                    return self._send({})
                self.send_error(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    engines.configure(state)
    engines.register_executor(executor.EXECUTOR)
    pipelines.register_pack(executor.PACK)
    monkeypatch.setattr(executor.time, "sleep", lambda s: None)
    yield state
    engines.configure(None)


@pytest.fixture
def comfy():
    fake = FakeComfy()
    yield fake
    fake.close()


def _engine(state, engine_id):
    slot = next(s for s in engines.describe(state) if s["id"] == "image-to-video")
    return next(e for e in slot["engines"] if e["id"] == engine_id)


def test_engines_say_what_is_missing_until_their_settings_and_weights_are_there(state, tmp_path):
    assert "comfy_url" in _engine(state, "freevideo")["problem"]
    assert "comfy_url" in _engine(state, "wan22")["problem"]
    assert [f["key"] for f in _engine(state, "wan22")["fields"]][:2] == ["comfy_url", "models_dir"]

    services.set_runtime(state, "freevideo", {"comfy_url": "http://127.0.0.1:1", "agent_url": "http://127.0.0.1:2"})
    assert "token_file" in _engine(state, "freevideo")["problem"]
    token = tmp_path / "agent.json"
    token.write_text(json.dumps({"token": "t"}), encoding="utf-8")
    services.set_runtime(state, "freevideo", {"token_file": str(token)})
    assert _engine(state, "freevideo")["problem"] is None

    weights = tmp_path / "wan"
    weights.mkdir()
    services.set_runtime(state, "wan22", {"comfy_url": "http://127.0.0.1:1", "models_dir": str(weights),
                                          "high_model": "high.safetensors"})
    problem = _engine(state, "wan22")["problem"]
    assert "high.safetensors" in problem and "wan_2.1_vae.safetensors" in problem
    for sub, key in engines.ENGINES["wan22"].body["weights"]["files"]:
        name = "high.safetensors" if key == "high_model" else engines.ENGINES["wan22"].body["defaults"][key]
        (weights / sub).mkdir(exist_ok=True)
        (weights / sub / name).write_bytes(b"0")
    assert _engine(state, "wan22")["problem"] is None
    assert jobs.OPERATIONS["image-to-video"].problem() is None


def test_the_wan_template_gets_typed_values_and_a_frame_count_of_four_k_plus_one(state):
    engine = engines.ENGINES["wan22"]
    known = executor.values(engine, {"size": "770x500", "prompt_prefix": "full body,", "high_model": "h.st"},
                            {"prompt": "calm idle", "seconds": 5.0, "seed": 99})
    graph = executor.fill(executor._graph(engine), {**known, "image": "bb/frame.png"})
    assert graph["12"]["inputs"]["length"] == 81 and graph["16"]["inputs"]["frame_rate"] == 16
    assert (graph["12"]["inputs"]["width"], graph["12"]["inputs"]["height"]) == (768, 496)
    assert graph["13"]["inputs"]["noise_seed"] == 99 and graph["14"]["inputs"]["noise_seed"] == 99
    assert graph["1"]["inputs"]["unet_name"] == "h.st"
    assert graph["2"]["inputs"]["unet_name"] == engine.body["defaults"]["low_model"]
    assert graph["10"]["inputs"]["text"] == "full body, calm idle"
    assert graph["11"]["inputs"]["text"].startswith("blurry")
    assert graph["9"]["inputs"]["image"] == "bb/frame.png"
    assert "{{" not in json.dumps(graph)


def test_a_structured_prompt_keeps_its_own_framing_and_an_unknown_name_is_an_error(state):
    engine = engines.ENGINES["freevideo"]
    known = executor.values(engine, {"prompt_prefix": "PREFIX"}, {"prompt": "[Shot 1] walk", "seconds": 12.345, "seed": 1})
    assert known["prompt"] == "[Shot 1] walk" and known["seconds"] == 10.0 and known["width"] == 768
    with pytest.raises(ValueError, match="nope"):
        executor.fill({"a": "{{nope}}"}, known)


def test_a_job_runs_the_graph_on_comfyui_and_keeps_the_video(state, comfy, tmp_path):
    services.set_runtime(state, "freevideo", {"comfy_url": comfy.url, "size": "700x700"})
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    (product / "art" / "frame.png").write_bytes(b"\x89PNG frame")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    sha = jobs.import_asset(companion, "owner", "frame", "product", "art/frame.png")["sha"]

    done = jobs.start_job(companion, "owner", "image-to-video", {"image": f"frame@{sha}"},
                          {"engine": "freevideo", "prompt": "a cat waves", "seconds": 3, "seed": 7}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    video = companion / "jobs" / done["id"] / done["outputs"]["video"]["file"]
    assert video.read_bytes() == b"ftypmp42-fake" and video.suffix == ".mp4"
    graph = comfy.graphs[0]
    assert graph["1"]["inputs"]["image"] == "bb/frame.png"
    assert graph["2"]["inputs"]["text"] == "a cat waves" and graph["2"]["inputs"]["seed"] == 7
    assert graph["2"]["inputs"]["width"] == 704 and graph["2"]["inputs"]["seconds"] == 3.0
    assert b"\x89PNG frame" in comfy.uploads[0]


def test_the_video_takes_the_shape_of_the_frame_at_the_area_of_the_size_setting(state):
    assert executor.fit_shape(768, 768, (1500, 2000), 64) == (576, 768)     # one view, 3:4
    assert executor.fit_shape(768, 768, (3000, 2000), 64) == (960, 640)     # two views side by side, 3:2
    assert executor.fit_shape(768, 768, (2000, 1500), 64) == (768, 576)
    assert executor.fit_shape(768, 768, (872, 907), 64) == (768, 768)       # an uneven shape: nearest aligned size
    assert max(executor.fit_shape(768, 768, (1, 100), 64)) <= 1536           # a strip stays within reach
    assert max(executor.fit_shape(768, 768, (100, 1), 64)) <= 1536
    engine = engines.ENGINES["freevideo"]
    known = executor.values(engine, {"size": "768x768"}, {"prompt": "walk", "seconds": 4}, frame=(1500, 2000))
    assert (known["width"], known["height"]) == (576, 768)
    wan = engines.ENGINES["wan22"]  # an engine that does not ask for it keeps its size setting
    known = executor.values(wan, {"size": "768x768"}, {"prompt": "walk", "seconds": 4}, frame=(1500, 2000))
    assert (known["width"], known["height"]) == (768, 768)


def test_a_job_with_a_portrait_frame_asks_comfyui_for_a_portrait_video(state, comfy, tmp_path):
    from PIL import Image

    services.set_runtime(state, "freevideo", {"comfy_url": comfy.url, "size": "768x768"})
    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    Image.new("RGB", (150, 200), (128, 128, 128)).save(product / "art" / "frame.png")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    sha = jobs.import_asset(companion, "owner", "frame", "product", "art/frame.png")["sha"]
    done = jobs.start_job(companion, "owner", "image-to-video", {"image": f"frame@{sha}"},
                          {"engine": "freevideo", "prompt": "she waves", "seconds": 3, "seed": 7}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    inputs = comfy.graphs[0]["2"]["inputs"]
    assert (inputs["width"], inputs["height"]) == (576, 768)


def test_without_a_frame_the_job_says_so_before_touching_comfyui(state, comfy, tmp_path):
    services.set_runtime(state, "freevideo", {"comfy_url": comfy.url})
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    failed = jobs.start_job(companion, "owner", "image-to-video", {}, {"engine": "freevideo", "prompt": "a cat"},
                            state_dir=state)
    assert failed["status"] == "failed" and "опорный кадр" in failed["error"]
    assert comfy.calls == []


def test_a_cancelled_job_takes_its_prompt_out_of_the_comfyui_queue(state, monkeypatch, tmp_path):
    fake = FakeComfy(finish=False)
    try:
        engine = engines.ENGINES["freevideo"]
        polls = []

        def cancel_after_two():
            polls.append(1)
            if len(polls) > 2:
                raise jobs.JobCancelled()
        monkeypatch.setattr(executor.jobs, "check_cancelled", cancel_after_two)
        with pytest.raises(jobs.JobCancelled):
            executor._queue(fake.url, {"1": {}}, tmp_path / "video.mp4", 60.0, "test")
        assert ("POST", "/queue") in fake.calls and ("POST", "/interrupt") in fake.calls
        assert json.loads(fake.bodies["/interrupt"]) == {"prompt_id": "p1"}
        assert engine.id == "freevideo"
    finally:
        fake.close()


def test_a_cancelled_job_never_interrupts_another_clients_prompt(state, monkeypatch, tmp_path):
    """A shared ComfyUI: /interrupt stops whatever runs. A job whose prompt still waits in the queue only
    takes it out; the prompt running now belongs to someone else and goes on."""
    fake = FakeComfy(finish=False, running="someone-elses")
    try:
        polls = []

        def cancel_after_two():
            polls.append(1)
            if len(polls) > 2:
                raise jobs.JobCancelled()
        monkeypatch.setattr(executor.jobs, "check_cancelled", cancel_after_two)
        with pytest.raises(jobs.JobCancelled):
            executor._queue(fake.url, {"1": {}}, tmp_path / "video.mp4", 60.0, "test")
        assert json.loads(fake.bodies["/queue"]) == {"delete": ["p1"]}
        assert ("POST", "/interrupt") not in fake.calls
    finally:
        fake.close()


def test_the_motion_pipeline_chains_the_video_slot_into_motion_capture(state):
    found = pipelines.register_pack(MOTION_PACK)
    assert found["pipelines"] == ["text-video-motion"]
    flow = pipelines.PIPELINES["text-video-motion"]
    video, motion = flow["steps"]
    assert video["operation"] == "image-to-video" and video["gate"] and motion["gate"]
    assert motion["operation"] == "video-to-motion" and motion["inputs"] == {"video": "video.video"}
    assert motion["params"]["engine"] == "gemx"
    slot = jobs.OPERATIONS["image-to-video"]
    assert "video" in slot.outputs and set(video["edit"]) <= set(slot.params.model_json_schema()["properties"])
    # The engine choice shows titles, not ids, in the gate form and the job form.
    engine = slot.params.model_json_schema()["properties"]["engine"]
    assert engine["enum_titles"] == {"freevideo": "FreeVideo (MiniMax H3)", "wan22": "Wan 2.2 I2V 14B (4 шага)"}


# ---- «Картинка по описанию»: Flux 2 Klein on this computer (V-116, перенос 5/9) --------------------------

def _project(tmp_path, picture: bool = False):
    from PIL import Image

    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    if picture:
        Image.new("RGB", (64, 96), (200, 40, 40)).save(product / "art" / "hero.png")
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    if picture:
        sha = jobs.import_asset(companion, "owner", "hero", "product", "art/hero.png")["sha"]
        return companion, {"image": f"hero@{sha}"}
    return companion, {}


def test_flux_is_ready_without_settings_because_comfyui_on_this_computer_is_its_default(state):
    slot = next(s for s in engines.describe(state) if s["id"] == "text-to-image")
    assert slot["outputs"] == ["picture"] and slot["optional"] == ["image"]
    flux = next(e for e in slot["engines"] if e["id"] == "flux2-klein")
    assert flux["problem"] is None
    assert executor.parse_size("832x1216 вертикальный", "1024x1024", 16) == (832, 1216)
    assert executor.parse_size("нечто", "1024x1024", 16) == (1024, 1024)


def test_a_picture_by_description_runs_flux_and_unloads_the_models_after_it(state, tmp_path):
    comfy = FakeComfy(result=("bb-image_00001_.png", b"\x89PNG picture"), idle=True)
    try:
        services.set_runtime(state, "flux2-klein", {"comfy_url": comfy.url, "steps": "100", "cfg": "2,5"})
        companion, inputs = _project(tmp_path)
        done = jobs.start_job(companion, "owner", "text-to-image", inputs,
                              {"engine": "flux2-klein", "prompt": "a red cat, three views", "seed": 5,
                               "size": "832x1216 вертикальный"}, state_dir=state)
        assert done["status"] == "preview", done.get("error")
        picture = companion / "jobs" / done["id"] / done["outputs"]["picture"]["file"]
        assert picture.read_bytes() == b"\x89PNG picture" and picture.suffix == ".png"
        graph = comfy.graphs[0]
        assert "20" not in graph  # no reference: the graph without LoadImage
        assert graph["4"]["inputs"]["text"] == "a red cat, three views"
        assert (graph["6"]["inputs"]["width"], graph["6"]["inputs"]["height"]) == (832, 1216)
        assert graph["7"]["inputs"]["steps"] == 60 and graph["10"]["inputs"]["cfg"] == 2.5  # clamped, typed
        assert graph["9"]["inputs"]["noise_seed"] == 5
        assert graph["1"]["inputs"]["unet_name"] == "flux-2-klein-base-9b-fp8.safetensors"
        assert ("POST", "/free") in comfy.calls and comfy.uploads == []
        assert done["progress"]["text"].startswith("Готово: 832×1216")
    finally:
        comfy.close()


def test_a_reference_picture_switches_to_the_graph_with_reference_latent(state, tmp_path):
    comfy = FakeComfy(result=("bb-image_00001_.png", b"\x89PNG picture"))
    try:
        services.set_runtime(state, "flux2-klein", {"comfy_url": comfy.url})
        companion, inputs = _project(tmp_path, picture=True)
        done = jobs.start_job(companion, "owner", "text-to-image", inputs,
                              {"engine": "flux2-klein", "prompt": "the same cat from the back"}, state_dir=state)
        assert done["status"] == "preview", done.get("error")
        graph = comfy.graphs[0]
        assert graph["20"]["inputs"]["image"] == "bb/frame.png" and graph["21"]["inputs"]["pixels"] == ["24", 0]
        # with a reference the distilled model works, as in the owner's ComfyUI scheme: the base one copies it
        assert graph["1"]["inputs"]["unet_name"] == "flux-2-klein-9b-fp8.safetensors"
        assert graph["7"]["inputs"]["steps"] == 4 and graph["10"]["inputs"]["cfg"] == 1.0
        assert graph["10"]["inputs"]["positive"] == ["22", 0] and graph["22"]["inputs"]["conditioning"] == ["4", 0]
        assert len(comfy.uploads) == 1
        # the shared input folder gets a name from the content: it never replaces someone else's «hero.png»
        assert b'filename="bb-' in comfy.uploads[0] and b"hero.png" not in comfy.uploads[0]
        assert ("POST", "/free") not in comfy.calls  # someone else's prompt runs: the models stay loaded
    finally:
        comfy.close()


def test_a_russian_description_goes_through_the_shared_translator(state, monkeypatch, tmp_path):
    from buildbible.extensions.motion_studio import translator

    asked = []
    monkeypatch.setattr(translator, "translate_ru_en",
                        lambda text, state_dir=None, about="": asked.append((text, about)) or "a red cat")
    comfy = FakeComfy(result=("bb-image_00001_.png", b"\x89PNG picture"))
    try:
        services.set_runtime(state, "flux2-klein", {"comfy_url": comfy.url, "prompt_prefix": "flat colours,"})
        companion, inputs = _project(tmp_path)
        done = jobs.start_job(companion, "owner", "text-to-image", inputs,
                              {"engine": "flux2-klein", "prompt": "рыжий кот"}, state_dir=state)
        assert done["status"] == "preview", done.get("error")
        assert asked[0][0] == "рыжий кот" and "picture" in asked[0][1]
        assert comfy.graphs[0]["4"]["inputs"]["text"] == "flat colours, a red cat"
    finally:
        comfy.close()


def test_a_setting_that_is_not_a_number_stops_the_job_with_its_name(state, tmp_path):
    comfy = FakeComfy(result=("bb-image_00001_.png", b"\x89PNG picture"))
    try:
        services.set_runtime(state, "flux2-klein", {"comfy_url": comfy.url, "steps": "много"})
        companion, inputs = _project(tmp_path)
        failed = jobs.start_job(companion, "owner", "text-to-image", inputs,
                                {"engine": "flux2-klein", "prompt": "a cat"}, state_dir=state)
        assert failed["status"] == "failed" and "steps" in failed["error"]
        assert comfy.graphs == []
    finally:
        comfy.close()


def test_a_chosen_view_adds_the_engines_own_words_that_the_translator_never_touches(state, monkeypatch, tmp_path):
    from buildbible.extensions.motion_studio import translator

    monkeypatch.setattr(translator, "translate_ru_en", lambda text, state_dir=None, about="": "the same ginger cat")
    comfy = FakeComfy(result=("bb-image_00001_.png", b"\x89PNG picture"))
    try:
        services.set_runtime(state, "flux2-klein", {"comfy_url": comfy.url})
        companion, inputs = _project(tmp_path, picture=True)
        done = jobs.start_job(companion, "owner", "text-to-image", inputs,
                              {"engine": "flux2-klein", "prompt": "тот же рыжий кот", "view": "сзади (спина)"},
                              state_dir=state)
        assert done["status"] == "preview", done.get("error")
        graph = comfy.graphs[0]
        assert graph["4"]["inputs"]["text"].startswith("single character, orthographic projection")
        assert "seen from directly behind" in graph["4"]["inputs"]["text"]
        assert graph["4"]["inputs"]["text"].endswith("the same ginger cat")
        assert graph["5"]["inputs"]["text"].endswith("front view, face, eyes, nose, mouth, side view")
    finally:
        comfy.close()
    slot = engines.SLOTS["text-to-image"]  # every view of the slot has the engine's words, but «как в описании»
    assert set(slot.params["view"]["choices"][1:]) == set(engines.ENGINES["flux2-klein"].body["views"])


# ---- a picture with more pixels (V-170) -----------------------------------------------------------------------------------------

def _four_times(fake):
    """What an enlarging model gives: every pixel of the picture that was sent, four by four."""
    import io

    from PIL import Image

    body = fake.uploads[-1]
    sent = Image.open(io.BytesIO(body[body.index(b"\x89PNG"):])).convert("RGB")
    fake.sent = sent
    out = io.BytesIO()
    sent.resize((sent.width * fake.by, sent.height * fake.by), Image.Resampling.NEAREST).save(out, "PNG")
    return out.getvalue()


def _enlarged(state, companion, inputs, params, by=4):
    comfy = FakeComfy(result=("bb-upscale_00001_.png", _four_times), idle=True)
    comfy.by = by
    try:
        services.set_runtime(state, "comfy-upscale", {"comfy_url": comfy.url})
        return comfy, jobs.start_job(companion, "owner", "picture-upscale", inputs, {"engine": "comfy-upscale", **params}, state_dir=state)
    finally:
        comfy.close()


def test_a_cut_out_figure_is_sent_on_white_and_a_picture_with_a_hole_as_it_is(tmp_path):
    """Under the see-through part lie scraps of the old background: a graph that drops the transparency would draw them."""
    from io import BytesIO
    from PIL import Image
    figure = Image.new("RGBA", (40, 40), (200, 30, 30, 0))
    figure.paste((10, 120, 10, 255), (10, 5, 30, 35))
    figure.putpixel((9, 20), (0, 0, 0, 128))
    figure.save(tmp_path / "cut.png")
    with Image.open(BytesIO(executor._on_white(tmp_path / "cut.png"))) as sent:
        assert sent.getpixel((2, 2)) == (255, 255, 255, 0) and sent.getpixel((20, 20)) == (10, 120, 10, 255) and sent.getpixel((9, 20)) == (127, 127, 127, 128)
    figure.convert("RGB").save(tmp_path / "plain.jpg")
    hole = Image.new("RGBA", (40, 40), (90, 90, 90, 255))
    hole.paste((1, 2, 3, 0), (10, 10, 20, 20))
    hole.save(tmp_path / "hole.png")
    for name in ("plain.jpg", "hole.png"):
        assert executor._on_white(tmp_path / name) == (tmp_path / name).read_bytes()


def test_a_picture_is_enlarged_and_its_seam_stays_closed(state, tmp_path):
    from PIL import Image

    companion, inputs = _project(tmp_path, picture=True)
    comfy, done = _enlarged(state, companion, inputs, {"seamless": True})
    assert done["status"] == "preview", done.get("error")
    picture = Image.open(companion / "jobs" / done["id"] / done["outputs"]["picture"]["file"])
    assert picture.size == (256, 384) and picture.convert("RGB").getpixel((0, 0)) == (200, 40, 40)
    assert comfy.sent.size == (64 + 64, 96 + 64)  # thirty-two pixels of the other side around it
    assert comfy.graphs[0]["2"]["inputs"]["model_name"] == "Faces\\realesr-general-x4v3.pth"  # found in its folder by the bare name
    assert ("POST", "/free") in comfy.calls and done["progress"]["text"] == "Готово: 256×384"
    assert not list((companion / "jobs" / done["id"]).rglob(".sent.png"))

    comfy, done = _enlarged(state, companion, inputs, {"times": "2"})
    assert Image.open(companion / "jobs" / done["id"] / done["outputs"]["picture"]["file"]).size == (128, 192) and comfy.sent.size == (64, 96)


def test_holes_of_a_picture_come_back_and_wrong_models_are_told_about(state, tmp_path):
    from PIL import Image

    companion, _ = _project(tmp_path)
    glass = Image.new("RGBA", (20, 10), (10, 200, 10, 255))
    glass.paste((0, 0, 0, 0), (0, 0, 10, 10))
    glass.save(tmp_path / "glass.png")
    kept = jobs.add_asset_file(companion, "owner", "glass", "glass.png", tmp_path / "glass.png")
    inputs = {"image": f"glass@{kept['sha']}"}
    _, done = _enlarged(state, companion, inputs, {})
    picture = Image.open(companion / "jobs" / done["id"] / done["outputs"]["picture"]["file"])
    assert picture.mode == "RGBA" and picture.getpixel((5, 5))[3] == 0 and picture.getpixel((75, 20)) == (10, 200, 10, 255)
    _, failed = _enlarged(state, companion, inputs, {"times": "2"}, by=2)
    assert failed["status"] == "failed" and "не в 4 раза" in failed["error"]
    services.set_runtime(state, "comfy-upscale", {"model": "none.pth"})
    _, failed = _enlarged(state, companion, inputs, {})
    assert failed["status"] == "failed" and "4x-Other.pth" in failed["error"]
