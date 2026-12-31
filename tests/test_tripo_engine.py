"""V-116, перенос 5/9: «Картинка → 3D-модель» by the Tripo API (from the game Bible).

Tripo is never called: the executor's HTTP step is replaced by a fake that answers like the API.
"""
import json

import pytest

from buildbible.extensions.image_services import tripo
from buildbible.onboarding import engines, jobs, pipelines, services
from buildbible.onboarding.adopt import adopt_project
from buildbible.extensions.image_services import gemini

K1, K2 = "tsk_first_key_aaaaaaaa", "tsk_second_key_bbbbbbb"
GLB = b"glTF\x02\x00\x00\x00-model"


class FakeTripo:
    def __init__(self, refuse_first: bool = False, final: str = "success"):
        self.calls, self.refuse_first, self.final = [], refuse_first, final

    def __call__(self, method, url, headers, data, timeout):
        key = headers.get("Authorization", "").removeprefix("Bearer ")
        self.calls.append((method, url.rsplit("/v3", 1)[-1], key))
        if url.startswith("https://cdn.example/"):
            return 200, GLB
        if self.refuse_first and key == K1:
            return 403, json.dumps({"code": 2010, "message": "no credits"}).encode()
        if url.endswith("/files"):
            return 200, json.dumps({"data": {"file_token": "tok-1"}}).encode()
        if url.endswith("/generation/image-to-model"):
            body = json.loads(data)
            assert body["file"] == {"type": "png", "file_token": "tok-1"} and body["model"] == "tripo-v3.1"
            return 200, json.dumps({"data": {"task_id": "task-9"}}).encode()
        if "/tasks/task-9" in url:
            out = {"pbr_model": "https://cdn.example/model.glb"} if self.final == "success" else {}
            return 200, json.dumps({"data": {"status": self.final, "progress": 100, "output": out}}).encode()
        return 404, b"{}"


@pytest.fixture
def state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    for name in list(__import__("os").environ):
        if name.startswith("TRIPO_API_KEY"):
            monkeypatch.delenv(name)
    engines.configure(state)
    engines.register_executor(gemini.EXECUTOR)
    engines.register_executor(tripo.EXECUTOR)
    pipelines.register_pack(gemini.PACK)
    monkeypatch.setattr(tripo, "_sleep", lambda s: None)
    yield state
    engines.configure(None)


def _project(tmp_path):
    from PIL import Image

    product = tmp_path / "product"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1.**\n", encoding="utf-8")
    Image.new("RGB", (40, 60), (10, 120, 200)).save(product / "art" / "hero.png")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    sha = jobs.import_asset(companion, "owner", "hero", "product", "art/hero.png")["sha"]
    return companion, {"image": f"hero@{sha}"}


def test_keys_come_from_the_environment_and_the_owners_file_in_order(state, monkeypatch, tmp_path):
    secrets = tmp_path / "tripo.env"
    secrets.write_text(f"# keys\nTRIPO_API_KEY={K2}\nTRIPO_API_KEY_2=not-a-key\nOTHER=tsk_zzzzzzzzzzzz\n", encoding="utf-8")
    monkeypatch.setenv("TRIPO_API_KEY", K1)
    assert tripo.keys({"keys_file": str(secrets)}) == [K1, K2]
    assert tripo.keys({}) == [K1]


def test_without_a_key_the_engine_says_how_to_connect_it(state):
    slot = next(s for s in engines.describe(state) if s["id"] == "image-to-model")
    engine = next(e for e in slot["engines"] if e["id"] == "tripo-api")
    assert "TRIPO_API_KEY" in engine["problem"] and engine["paid"] == "40 кредитов Tripo за модель"


def test_the_owner_gets_a_model_and_a_refused_key_hands_over_to_the_next(state, monkeypatch, tmp_path):
    fake = FakeTripo(refuse_first=True)
    monkeypatch.setattr(tripo, "_http", fake)
    monkeypatch.setenv("TRIPO_API_KEY", K1)
    monkeypatch.setenv("TRIPO_API_KEY_2", K2)
    companion, inputs = _project(tmp_path)
    done = jobs.start_job(companion, "owner", "image-to-model", inputs, {"engine": "tripo-api"}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    folder = companion / "jobs" / done["id"]
    assert (folder / done["outputs"]["model"]["file"]).read_bytes() == GLB
    task = json.loads((folder / "out" / "tripo_task.json").read_text(encoding="utf-8"))
    assert task["task_id"] == "task-9" and task["key"] == 2
    assert K1 not in json.dumps(task) and K2 not in json.dumps(task)
    assert not any(key == K1 and path.startswith("/generation") for _, path, key in fake.calls)
    assert ("GET", "https://cdn.example/model.glb".rsplit("/v3", 1)[-1], "") in fake.calls  # the link gets no key


def test_a_failed_task_says_it_is_already_paid_and_never_names_the_key(state, monkeypatch, tmp_path):
    monkeypatch.setattr(tripo, "_http", FakeTripo(final="failed"))
    monkeypatch.setenv("TRIPO_API_KEY", K1)
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "owner", "image-to-model", inputs, {"engine": "tripo-api"}, state_dir=state)
    assert failed["status"] == "failed"
    assert "task-9" in failed["error"] and "уже оплачено" in failed["error"] and K1 not in failed["error"]


def test_an_agent_cannot_spend_tripo_credits(state, monkeypatch, tmp_path):
    fake = FakeTripo()
    monkeypatch.setattr(tripo, "_http", fake)
    monkeypatch.setenv("TRIPO_API_KEY", K1)
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "agent:codex", "image-to-model", inputs, {"engine": "tripo-api"},
                            state_dir=state)
    assert failed["status"] == "failed" and "только владелец" in failed["error"] and fake.calls == []


def test_all_keys_refused_means_nothing_was_paid(state, monkeypatch, tmp_path):
    fake = FakeTripo(refuse_first=True)
    monkeypatch.setattr(tripo, "_http", fake)
    monkeypatch.setenv("TRIPO_API_KEY", K1)
    services.set_runtime(state, "tripo-api", {"model": "tripo-v3.1"})
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "owner", "image-to-model", inputs, {"engine": "tripo-api"}, state_dir=state)
    assert failed["status"] == "failed" and "ничего не списано" in failed["error"] and "нет кредитов" in failed["error"]
