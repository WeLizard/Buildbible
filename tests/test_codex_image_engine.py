"""V-116, перенос 5/9: «Картинка по описанию» by the image tool of the Codex CLI (from the game Bible).

A fake Codex — a small Python program — prints the same JSON lines and leaves the picture where Codex does.
"""
import json
import sys
import textwrap

import pytest

from buildbible.extensions.comfy_workflow import executor as comfy
from buildbible.extensions.image_services import codex, gemini
from buildbible.onboarding import engines, jobs, pipelines
from buildbible.onboarding.adopt import adopt_project

FAKE = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    brief = sys.stdin.buffer.read().decode("utf-8")  # Codex reads UTF-8, whatever the console's code page
    Path("brief.txt").write_text(brief + "\\n--argv--\\n" + json.dumps(sys.argv[1:]), encoding="utf-8")
    if "FAIL" in brief:
        print(json.dumps({"type": "thread.started", "thread_id": "t-0"}))
        print(json.dumps({"type": "turn.failed", "error": {"message": "usage limit reached"}}))
        sys.exit(1)
    folder = Path(os.environ["CODEX_HOME"]) / "generated_images" / "t-1"
    folder.mkdir(parents=True, exist_ok=True)
    print(json.dumps({"type": "thread.started", "thread_id": "t-1"}), flush=True)
    (folder / "ig_1.png").write_bytes(b"\\x89PNG codex")
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}))
    print(json.dumps({"type": "turn.completed"}))
''')


@pytest.fixture
def state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    script = tmp_path / "fake_codex.py"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(codex, "executable", lambda: ([sys.executable, str(script)], {}))
    engines.configure(state)
    for module in (codex, gemini):
        engines.register_executor(module.EXECUTOR)
    pipelines.register_pack(gemini.PACK)  # codex is read before the local engine: the local one stays the default
    engines.register_executor(comfy.EXECUTOR)
    pipelines.register_pack(comfy.PACK)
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


def test_the_order_of_engines_is_local_then_subscription_then_paid(state):
    schema = jobs.OPERATIONS["text-to-image"].params.model_json_schema()["properties"]["engine"]
    assert schema["enum"] == ["flux2-klein", "codex-image", "gemini-image"] and schema["default"] == "flux2-klein"


def test_codex_draws_the_picture_from_a_brief_with_the_reference_and_the_view(state, tmp_path):
    companion, inputs = _project(tmp_path)
    done = jobs.start_job(companion, "agent:claude", "text-to-image", inputs,
                          {"engine": "codex-image", "prompt": "тот же кот", "view": "сзади (спина)",
                           "size": "832x1216 вертикальный"}, state_dir=state)
    assert done["status"] == "preview", done.get("error")
    folder = companion / "jobs" / done["id"]
    assert (folder / done["outputs"]["picture"]["file"]).read_bytes() == b"\x89PNG codex"
    brief, argv = (folder / "out" / "brief.txt").read_text(encoding="utf-8").split("\n--argv--\n")
    assert "exactly one image" in brief and "portrait" in brief and "тот же кот" in brief
    assert "View: single character, orthographic projection" in brief and "Avoid: front view" in brief
    assert "reference image defines only the identity" in brief
    argv = json.loads(argv)
    assert argv[:5] == ["exec", "--skip-git-repo-check", "-s", "read-only", "--json"] and argv[-1] == "-"
    assert argv[argv.index("-i") + 1].endswith("hero.png")
    assert done["progress"]["text"] == "Готово: Codex, portrait"


def test_a_failed_turn_tells_the_reason(state, tmp_path):
    companion, inputs = _project(tmp_path)
    failed = jobs.start_job(companion, "owner", "text-to-image", {},
                            {"engine": "codex-image", "prompt": "FAIL please"}, state_dir=state)
    assert failed["status"] == "failed" and "usage limit reached" in failed["error"]
