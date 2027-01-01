"""Контракт общего задания Ajian Motion без установки отдельного движка на CI."""
import json
from pathlib import Path

import pytest

from buildbible.extensions.motion_studio import ajian, engine_exec
from buildbible.onboarding import engines


PACK = Path(ajian.__file__).parent / "pack"


def _pack(name):
    return json.loads((PACK / name).read_text(encoding="utf-8"))


def test_recipe_slot_and_receipt(tmp_path):
    slot = engines.parse_slot(_pack("slots/procedural-motion.json"))
    engine = engines.parse_engine(_pack("engines/ajian-motion.json"))
    assert not slot.gpu and not slot.ai and not slot.inputs
    assert engine.slot == slot.id and engine.body["adapter"] in engine_exec.ADAPTERS
    params = engines.params_model(slot, [engine])(engine=engine.id)
    recipe = ajian.parse(params.recipe_json)
    shift, wave, nod = recipe["events"]
    assert shift["side"] == wave["side"] == "right" and wave["cycles"] == 2
    assert nod["cycles"] == 1
    assert ajian.problem({"code": str(tmp_path)})
    assert slot.params["recipe_json"]["max_length"] == ajian.MAX_RECIPE
    for filename in engine_exec.OUTPUTS.values():
        (tmp_path / filename).touch()
    with pytest.raises(ValueError, match="recipe.json"):
        engine_exec._outputs(tmp_path, engine)
    for filename in ajian.ARTIFACTS.values():
        (tmp_path / filename).touch()
    assert set(engine_exec._outputs(tmp_path, engine)) == {*slot.outputs, *slot.extra_outputs}


def test_modes():
    assert ajian.parse('{"mode":"walk","seconds":1.5}')["speed"] == 1.18
    assert ajian.parse('{"mode":"run","seconds":4}')["speed"] == 3.42
    assert "speed" not in ajian.parse('{"mode":"sprint","seconds":9}')
    poses = [[0, 1, 0] + [0, 0, 0, 1] * 51] * 2
    assert ajian.parse(json.dumps(dict(mode="reconstruct", poses=poses, seconds=3)))["keys"] == 21


@pytest.mark.parametrize("bad", [
    "null", "[]", "{", '{"mode":"run","speed":NaN,"seconds":2}', '{"mode":"run","seconds":1e309}',
    '{"mode":"sprint","speed":1,"seconds":2}', '{"mode":"run","speed":true,"seconds":3}',
    '{"mode":"run","seconds":3,"args":"--out=elsewhere"}', '{"mode":"walk","seconds":10}',
    '{"mode":"gesture","seconds":2,"events":[{"kind":"nod","at":1.2,"duration":2}]}',
    '{"mode":"gesture","seconds":2,"events":[{"kind":"rotate","at":0.2,"duration":1,"xyz":[0,0,"nan"]}]}',
    '{"mode":"reconstruct","seconds":1,"poses":[[0],[0]]}',
    json.dumps(dict(mode="reconstruct", seconds=3, poses=[[0] * 207] * 2)),
    json.dumps(dict(mode="gesture", seconds=3, events=[dict(kind="bow", at=.2, duration=1)] * 49)),
])
def test_bad_input(bad):
    with pytest.raises(ValueError):
        ajian.parse(bad)


def test_motion_python_probe_does_not_read_mcp_transport(monkeypatch, tmp_path):
    import subprocess
    from buildbible.extensions.motion_studio import providers

    exe = tmp_path / "python"
    exe.touch()
    monkeypatch.setattr(providers, "python_cmd", lambda _: [str(exe)])
    monkeypatch.setattr(providers, "_PROBE_CACHE", {})

    def launch(cmd, **kwargs):
        assert kwargs["stdin"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(cmd, 0, '{"numpy":true,"scipy":true,"PIL":true}', "")

    monkeypatch.setattr(providers.subprocess, "run", launch)
    assert providers.probe_python(force=True)["scipy"]
