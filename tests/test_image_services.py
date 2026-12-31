"""V-116, перенос 5/9: paid picture services as engines of the shared slots (Gemini API from the game Bible).

Google is never called: the executor's HTTP step is replaced, and the test sees the request that would be sent.
"""
import base64
import json

import pytest

from buildbible.extensions.comfy_workflow import executor as comfy
from buildbible.extensions.image_services import gemini
from buildbible.onboarding import engines, jobs, pipelines
from buildbible.onboarding.adopt import adopt_project

PNG = b"\x89PNG\r\n\x1a\n-gemini-picture"


@pytest.fixture
def state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    engines.configure(state)
    engines.register_executor(gemini.EXECUTOR)
    pipelines.register_pack(gemini.PACK)  # the paid engine is read first: it must still not be the default
    engines.register_executor(comfy.EXECUTOR)
    pipelines.register_pack(comfy.PACK)
    yield state
    engines.configure(None)


@pytest.fixture
def google(monkeypatch):
    sent = []

    def post(url, key, body, timeout):
        sent.append({"url": url, "key": key, "body": body})
        return 200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "here it is"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(PNG).decode()}}]}}]}

    monkeypatch.setattr(gemini, "_post", post)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key-123")
    return sent


def _project(tmp_path, picture=False):
    from PIL import Image

    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    if picture:
        Image.new("RGB", (40, 60), (10, 120, 200)).save(product / "art" / "hero.png")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    if not picture:
        return companion, {}
    sha = jobs.import_asset(companion, "owner", "hero", "product", "art/hero.png")["sha"]
    return companion, {"image": f"hero@{sha}"}


def test_the_free_engine_stays_the_default_and_the_form_knows_the_price(state):
    schema = jobs.OPERATIONS["text-to-image"].params.model_json_schema()["properties"]["engine"]
    assert schema["default"] == "flux2-klein"
    assert schema["enum"][-1] == "gemini-image"
    assert "$0.04" in schema["enum_paid"]["gemini-image"] and "flux2-klein" not in schema["enum_paid"]
    slot = next(s for s in engines.describe(state) if s["id"] == "text-to-image")
    assert next(e for e in slot["engines"] if e["id"] == "gemini-image")["paid"].startswith("около $0.04")


def test_the_form_knows_which_fields_an_engine_does_not_read(state):
    def told(slot):
        return jobs.OPERATIONS[slot].params.model_json_schema()["properties"]["engine"]
    picture, model = told("text-to-image"), told("image-to-model")
    assert picture["enum_idle"] == {"codex-image": ["seed"], "gemini-image": ["seed"]}
    assert picture["enum_english"] == ["flux2-klein"], "only this one gets a Russian description translated"
    assert model["enum_idle"]["comfy-3d-solid"] == ["faces", "texture"] and "faces" not in model["enum_idle"]["comfy-3d-game"]
    slot = engines.SLOTS["image-to-model"]
    assert all(name in slot.params for names in model["enum_idle"].values() for name in names)
    with pytest.raises(ValueError, match="body.idle"):
        engines.parse_engine({"id": "x", "title": "X", "slot": "s", "executor": "e", "body": {"idle": "seed"}})


def test_without_a_key_the_engine_says_where_the_key_goes(state, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    slot = next(s for s in engines.describe(state) if s["id"] == "text-to-image")
    assert "GEMINI_API_KEY" in next(e for e in slot["engines"] if e["id"] == "gemini-image")["problem"]


def test_an_agent_cannot_start_a_paid_engine_and_google_is_never_called(state, google, tmp_path):
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "agent:claude", "text-to-image", inputs,
                            {"engine": "gemini-image", "prompt": "a red cat"}, state_dir=state)
    assert failed["status"] == "failed" and "только владелец" in failed["error"]
    assert google == []


def test_the_owner_gets_a_picture_with_the_reference_inside_and_the_view_words(state, google, tmp_path):
    companion, inputs = _project(tmp_path, picture=True)
    done = jobs.start_job(companion, "owner", "text-to-image", inputs,
                          {"engine": "gemini-image", "prompt": "the same cat", "view": "сзади (спина)",
                           "size": "832x1216 вертикальный"}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    picture = companion / "jobs" / done["id"] / done["outputs"]["picture"]["file"]
    assert picture.read_bytes() == PNG
    sent = google[0]
    assert sent["url"].endswith("gemini-2.5-flash-image:generateContent") and sent["key"] == "secret-key-123"
    parts = sent["body"]["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/png" and base64.b64decode(parts[0]["inline_data"]["data"])
    assert parts[1]["text"].startswith("single character, orthographic projection") and "the same cat" in parts[1]["text"]
    assert "Avoid: front view" in parts[1]["text"]
    assert sent["body"]["generationConfig"]["imageConfig"]["aspectRatio"] == "2:3"
    request = (companion / "jobs" / done["id"] / "out" / "request.json").read_text(encoding="utf-8")
    assert "secret-key-123" not in request and json.loads(request)["paid"].startswith("около $0.04")


def test_an_answer_without_a_picture_says_why_and_never_shows_the_key(state, monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key-123")
    monkeypatch.setattr(gemini, "_post", lambda url, key, body, timeout: (400, {"error": {
        "message": "bad request for key secret-key-123"}}))
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "owner", "text-to-image", inputs,
                            {"engine": "gemini-image", "prompt": "a red cat"}, state_dir=state)
    assert failed["status"] == "failed" and "400" in failed["error"]
    assert "secret-key-123" not in failed["error"] and "***" in failed["error"]
