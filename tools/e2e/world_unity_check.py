"""«Отправка в игру» of «План мира» (V-146) in a real Unity: a throwaway project gets the adapter, the Studio's side asks, the adapter takes it
by its own way of waiting, and after every step the scene is told in facts and looked at in pictures.

    python tools/e2e/world_unity_check.py --unity "C:/Program Files/Unity/Hub/Editor/6000.1.4f1/Editor/Unity.exe" --out world-unity-result

``--compile`` only puts the adapter together with the editor's own compiler, which takes seconds and no queue; the whole check begins with it too.

It is heavy (a project is made and read by the engine), so it is not among the tests of every day: run it when the adapter
(``extensions/world_unity/BuildBibleWorld.cs``) or ``world_plan/send.py`` has changed. The project is deleted at the end, the pictures stay in ``--out``.

By hand: it needs an installed Unity with a licence.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from buildbible.extensions.world_plan import make, send  # noqa: E402
from buildbible.onboarding import world_map as wm  # noqa: E402

ADAPTER = REPO / "src/buildbible/extensions/world_unity/BuildBibleWorld.cs"
TOWN, WHO = "Town", "owner"
CRATE = "Assets/Props/Crate.prefab"
MADE = {"Village": ("settlement", {"size": 100, "density": 50, "houses": 4, "needs": ["plaza", "water"], "setting": "suburb"}, "square"), "Valley": ("terrain", None, "valley"),
        "Vault": ("dungeon", None, "chain"), "Home": ("house", None, "hall")}


# ---- what the Studio asks, step by step: the engine calls it between its own steps ------------------------------------

def _save(companion, name, edits):
    wm.save_edits(companion, name, {"edits": edits}, wm.read_edits(companion, name)[1], WHO)


def _all(product, companion, name):
    got = send.state(product, companion, name)
    return send.send(product, companion, name, [r["id"] for r in got["rows"]], got["seen"], WHO)


def _arrived(product, companion, name, left=()):
    got = send.state(product, companion, name)
    got["rows"] = [r for r in got["rows"] if r["id"] not in left]
    assert not got["rows"] and not got["waiting"] and got["report"]["mine"] and not got["report"]["bad"] and not got["report"]["error"], json.dumps({k: got[k] for k in ("rows", "waiting", "report")}, ensure_ascii=False)[:3000]
    return got


def stage(step: str, root: Path) -> None:
    product, companion = root / "game", root / "comp"
    if step == "first":
        dump = wm.read_dump(companion / "world" / TOWN / wm.DUMP)
        ids = {o["name"]: o["id"] for o in dump["objects"]}
        _save(companion, TOWN, [{"id": "crate", "op": "place", "prefab": CRATE, "x": 8, "z": -4, "yaw": 30, "ground": True, "centre": True},
                                {"id": "box", "op": "place", "stub": [1, 1.2, .6], "name": "Ящик", "x": -8, "z": -4, "yaw": 0, "ground": True},
                                {"id": "table", "op": "move", "target": ids["Table"], "x": 2, "y": .375, "z": 8, "yaw": 45, "ground": False},
                                {"id": "cup", "op": "remove", "target": ids["Cup"]},
                                {"id": "lane", "op": "road", "points": [-20, -10, -12, 4, -12, 20], "width": 3, "kind": "road"}])
        _all(product, companion, TOWN)
    elif step == "second":
        assert _arrived(product, companion, TOWN)["report"]["good"] == 5
        edits = {e["id"]: e for e in wm.read_edits(companion, TOWN)[0]["edits"]}
        edits["crate"].update(x=12)
        _save(companion, TOWN, [edits["crate"], edits["box"], edits["lane"]])
        rows = {r["id"]: (r["group"], r["state"]) for r in send.state(product, companion, TOWN)["rows"]}
        assert rows == {"crate": ("moved", "changed"), "table": ("moved", "back"), "cup": ("added", "back")}, rows
        _all(product, companion, TOWN)
    elif step == "back":
        _arrived(product, companion, TOWN)
        send.back(product, companion, TOWN, WHO)
    elif step == "clear":
        rows = send.state(product, companion, TOWN)["rows"]
        assert len(rows) == 3, rows
        _save(companion, TOWN, [])
        _all(product, companion, TOWN)
    elif step == "nested":                          # a thing within a thing, a lamp on a wall, a part of a prefab; what the scene has now is read anew
        _arrived(product, companion, TOWN)
        dump = wm.read_dump(companion / "world" / TOWN / wm.DUMP)
        ids = {o["name"]: o["id"] for o in [*dump["objects"], *(dump.get("instances") or [])]}
        _save(companion, TOWN, [{"id": "plate", "op": "move", "target": ids["Plate"], "x": 8, "y": .9, "z": 3, "yaw": 0, "ground": False},      # the child is named before its parent
                                {"id": "desk", "op": "move", "target": ids["Desk"], "x": 8, "z": 2, "yaw": 90, "ground": True},
                                {"id": "lamp", "op": "move", "target": ids["Lamp"], "x": -5, "z": 9, "yaw": 90, "ground": True},
                                {"id": "part", "op": "remove", "target": next(o["id"] for o in dump["objects"] if o["name"] == "Body")},
                                {"id": "chest", "op": "place", "stub": [1, 1, 1], "name": "Сундук", "x": 14, "z": 10, "yaw": 0, "ground": True}])
        _all(product, companion, TOWN)
    elif step == "hands":                           # a person has moved the desk by hand and put a lamp of their own into the chest: only the lamp goes from the plan
        got = send.state(product, companion, TOWN)
        assert {r["id"]: r["state"] for r in got["rows"]} == {"desk": "hand", "plate": "hand"}, got["rows"]       # the plate has gone along with the desk
        edits = {e["id"]: e for e in wm.read_edits(companion, TOWN)[0]["edits"]}
        edits.pop("lamp"), edits.pop("chest")
        _save(companion, TOWN, list(edits.values()))
        got = send.state(product, companion, TOWN)
        send.send(product, companion, TOWN, ["lamp", "chest"], got["seen"], WHO)
    elif step == "home":
        _arrived(product, companion, TOWN, left=["desk", "plate"])
        _save(companion, TOWN, [])
        _all(product, companion, TOWN)
    elif step == "taken":                           # the desk goes, the plate that stood on it is put on the floor
        _arrived(product, companion, TOWN)
        ids = {o["name"]: o["id"] for o in wm.read_dump(companion / "world" / TOWN / wm.DUMP)["objects"]}
        _save(companion, TOWN, [{"id": "desk", "op": "remove", "target": ids["Desk"]}, {"id": "plate", "op": "move", "target": ids["Plate"], "x": 11, "y": .05, "z": 4, "yaw": 0, "ground": False},
                                {"id": "stool", "op": "place", "prefab": CRATE, "x": 0, "z": 14, "yaw": 0, "ground": True, "centre": True}])
        _all(product, companion, TOWN)
    elif step == "given":
        _arrived(product, companion, TOWN)
        dump = wm.read_dump(companion / "world" / TOWN / wm.DUMP)
        names = {o["name"] for o in [*dump["objects"], *dump["instances"]]}
        assert {"Plate", "Own cup", "BB King-size"} <= names and not {"Desk", "BB stool"} & names, names
        _save(companion, TOWN, [])
        _all(product, companion, TOWN)
    elif step == "lost":                            # the scene was closed without being saved after «first»-like work: nothing of it is there
        _save(companion, TOWN, [{"id": "crate", "op": "place", "prefab": CRATE, "x": 8, "z": -4, "yaw": 30, "ground": True, "centre": True}])
        _all(product, companion, TOWN)
    elif step == "found":
        got = send.state(product, companion, TOWN)
        assert [r["id"] for r in got["rows"]] == ["crate"] and not got["unsaved"], "a scene that was closed without being saved has nothing of it"
        _save(companion, TOWN, [])
    elif step == "made":
        for title, (kind, rules, layout) in MADE.items():
            assert make.apply(companion, make.make(companion, kind, rules, layout, 3), title, WHO)["map"] == title
            if title == "Valley":                   # a road of a made map: its colour comes with it, its height is not of the scene that is open beside it
                _save(companion, title, [{"id": "way", "op": "road", "points": [-10, -20, 10, -20], "width": 3, "kind": "road"}])
            _all(product, companion, title)
    elif step == "again":
        for title in MADE:
            assert _arrived(product, companion, title)["report"]["saved"], title
        dump = wm.read_dump(companion / "world" / "Village" / wm.DUMP)
        one, two = [o["id"] for o in dump["objects"] if (o.get("make") or {}).get("what") == "tree"][:2]
        _save(companion, "Village", [*(wm.read_edits(companion, "Village")[0].get("edits") or []), {"id": "t1", "op": "move", "target": one, "x": 0, "z": 0, "yaw": 0, "ground": True}, {"id": "t2", "op": "remove", "target": two}])
        _all(product, companion, "Village")
    elif step == "end":
        for title in MADE:
            _arrived(product, companion, title)
    elif step == "gone":
        assert "map" in [r["id"] for r in send.state(product, companion, "Home")["rows"]], "the scene of a map was thrown away: the map is not in the game any more"
    else:
        raise SystemExit(f"no such step: {step}")


# ---- what must be there --------------------------------------------------------------------------------------------

class Told:
    """The scene after a step."""

    def __init__(self, root: Path, step: str):
        self.doc = json.loads((root / "facts" / f"{step}.json").read_text(encoding="utf-8"))
        self.all = {o["path"]: o for o in self.doc["objects"]}

    def __getitem__(self, end):
        found = [o for p, o in self.all.items() if p.split("/")[-1] == end and "как было" not in p]
        assert len(found) == 1, (end, [o["path"] for o in found])
        return found[0]

    def places(self):
        """Where things of the scene stood before the edits: it is kept only while they stand elsewhere. The list of what stands lies beside it."""
        return [p for p in self.all if "как было/" in p and "/стоит" not in p]

    def ours(self):
        return sorted(p.split("/")[-1] for p in self.all if p.split("/")[-1].startswith("BB "))


def at(o, x, z, y=None):
    p = o["pos"]
    return math.dist((p["x"], p["z"]), (x, z)) < .01 and (y is None or abs(p["y"] - y) < .01)


def judge(root: Path) -> None:
    first = Told(root, "first")
    crate, table, cup = first["BB crate"], first["Table"], first["Cup"]
    body = next(o for p, o in first.all.items() if p.endswith("BB crate/Body"))
    middle = [(body["min"][k] + body["max"][k]) / 2 for k in "xz"]
    assert math.dist(middle, (8, -4)) < .02 and abs(body["min"]["y"]) < .02, ("a model with its origin far away stands by the middle of its bottom", body)
    assert at(table, 2, 8, .375) and abs(table["yaw"] - 45) < .1 and not cup["active"] and cup["tag"] == "EditorOnly"
    lane = first["BB lane"]
    assert lane["collider"] and lane["material"] and 0 <= lane["min"]["y"] < .1 and lane["max"]["y"] < .2, lane
    assert abs(first["BB box"]["min"]["y"]) < .02 and first["BB box"]["shader"].startswith("Universal Render Pipeline")
    assert first.ours() == ["BB box", "BB crate", "BB lane"] and first.doc["dirty"], "the scene of the person is changed and not saved"
    undone = Told(root, "undone")
    assert at(undone["Table"], -3, 2, .375) and undone["Cup"]["active"] and undone["Cup"]["tag"] == "Player" and undone.ours() == [], "one Ctrl+Z takes back all of it"
    assert Told(root, "redone").ours() == first.ours()

    second = Told(root, "second")
    assert at(second["Table"], -3, 2, .375) and abs(second["Table"]["yaw"]) < .1 and second["Cup"]["active"] and second["Cup"]["tag"] == "Player", "what was taken back stands where it stood, after the scene was closed and opened too"
    assert second.ours() == first.ours() and first.places() and not second.places()
    assert abs(second["BB crate"]["pos"]["x"] - crate["pos"]["x"] - 4) < .01, "the same thing has moved, no second one has come"
    back = Told(root, "back")
    assert at(back["Table"], 2, 8, .375) and not back["Cup"]["active"] and at(back["BB crate"], crate["pos"]["x"], crate["pos"]["z"])
    clear = Told(root, "clear")
    assert clear.ours() == [] and at(clear["Table"], -3, 2, .375) and clear["Cup"]["active"], "nothing of ours is left"
    before = {p: (o["pos"], o["tag"], o["active"]) for p, o in undone.all.items() if not p.startswith("BuildBible")}
    assert {p: (o["pos"], o["tag"], o["active"]) for p, o in clear.all.items() if not p.startswith("BuildBible")} == before

    nested = Told(root, "nested")
    assert at(nested["Desk"], 8, 2, .4) and at(nested["Plate"], 8, 3, .9), "a thing within a thing that has moved stands where it was asked to"
    assert at(nested["Lamp"], -5, 9, 2.5) and abs(nested["Lamp"]["yaw"] - 90) < .1, "a lamp is as high over the ground as it was"
    body = [o for p, o in nested.all.items() if p.endswith("Crate/Body")]
    assert len(body) == 1 and not body[0]["active"] and body[0]["tag"] == "EditorOnly"
    hands = Told(root, "hands")
    assert not next(o for p, o in hands.all.items() if p.endswith("Crate/Body"))["active"], "a part of a prefab stays switched off after the scene was closed and opened"
    assert at(hands["Desk"], 11, 2) and at(hands["Plate"], 11, 3), "what a person has moved by hand is not touched, what lies on it either"
    assert at(hands["Lamp"], -3, 12, 2.5) and hands["Own lamp"]["active"] and hands.ours() == [], "the chest has gone, what a person had put into it has not"
    home = Told(root, "home")
    assert at(home["Desk"], 11, 2) and next(o for p, o in home.all.items() if p.endswith("Crate/Body"))["active"], "what was moved by hand stays there, the rest comes back"
    assert not home.places()
    taken = Told(root, "taken")
    assert not taken["Desk"]["active"] and taken["Plate"]["active"] and at(taken["Plate"], 11, 4, .05) and taken["Plate"]["tag"] == "Untagged", "a thing that is put on the floor does not go away with the desk it stood on"
    given = Told(root, "given")
    assert given["Desk"]["active"] and at(given["Plate"], 11, 3, .9) and "Desk/Plate" in given.all, "both are back, one on the other"
    assert given.ours() == ["BB King-size"] and given["Own cup"]["active"], "what is not ours stays, whatever it is called and wherever it lies"

    assert not Told(root, "made").doc["dirty"], "the scene that was open is not touched by the maps that are made"
    for title in MADE:
        told = Told(root, f"made-{title}")
        asked = json.loads((root / "comp" / "world" / title / "send" / "before.json").read_text(encoding="utf-8")) if title == "Village" else json.loads((root / "comp" / "world" / title / "send" / "request.json").read_text(encoding="utf-8"))
        assert told.ours() == sorted(f"BB {e['id']}" for e in asked["edits"]) and len(told.ours()) > 5, title
        shown = [o for o in told.all.values() if o["mesh"]]
        assert shown and all(o["material"] and "Error" not in o["shader"] and o["shader"].startswith("Universal") for o in shown), title
        assert sum(o["path"].split("/")[-1] == "Солнце" for o in told.all.values()) == 1
        if title == "Valley":
            assert told["BB way"]["material"].startswith("BB #") and told["BB way"]["max"]["y"] - told["BB way"]["min"]["y"] < 6, told["BB way"]
        print(f"{title}: {len(told.ours())} objects")
    one, two = Told(root, "made-Village"), Told(root, "again-Village")
    assert len(two.ours()) == len(one.ours()) - 1 and set(two.ours()) < set(one.ours()), "one tree has gone, nothing came twice"
    moved = [n for n in two.ours() if not at(two[n], one[n]["pos"]["x"], one[n]["pos"]["z"])]
    assert len(moved) == 1 and at(two[moved[0]], 0, 0)


def compiled(unity: str, source: Path = ADAPTER) -> None:
    """A slip of the pen in the adapter is told before the engine makes a project for it."""
    data = Path(unity).parent / "Data"
    csc, dotnet = data / "DotNetSdkRoslyn/csc.dll", next(iter(data.glob("NetCoreRuntime/dotnet*")), None) or shutil.which("dotnet")
    if not csc.is_file() or not dotnet:
        return print("the editor's compiler is not where it usually is: the engine itself will tell of mistakes")
    libraries = [p for mask in ("NetStandard/ref/2.1.0/netstandard.dll", "NetStandard/compat/2.1.0/shims/netfx/*.dll", "Managed/UnityEngine/*.dll") for p in data.glob(mask)]
    with tempfile.TemporaryDirectory(prefix="world-unity-", ignore_cleanup_errors=True) as folder:
        asked = Path(folder) / "asked.rsp"
        asked.write_text("\n".join(["-target:library", "-nologo", "-nostdlib+", "-langversion:9.0", "-warn:0", "-define:UNITY_EDITOR", "-utf8output", "-preferreduilang:en-US",
                                    f'"-out:{Path(folder) / "adapter.dll"}"', *(f'"-r:{p}"' for p in libraries), f'"{source}"']), encoding="utf-8")
        run = subprocess.run([str(dotnet), str(csc), "-noconfig", f"@{asked}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if run.returncode:
        raise SystemExit(run.stdout.decode("utf-8", "replace"))


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("--compile", action="store_true", help="only see whether the adapter can be put together")
    ask.add_argument("--unity"), ask.add_argument("--out", default=""), ask.add_argument("--stage", default=""), ask.add_argument("root", nargs="?")
    ask.add_argument("--urp", default="17.1.0", help="the version of the render pipeline that comes with this editor")
    got = ask.parse_args()
    if got.stage:
        return stage(got.stage, Path(got.root))
    compiled(got.unity)
    if got.compile:
        return print("world_unity_check: the adapter is put together")
    with tempfile.TemporaryDirectory(prefix="world-unity-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        game, editor = root / "game", root / "game" / "Assets" / "Editor"
        editor.mkdir(parents=True), (game / "Packages").mkdir(), (root / "comp" / "world").mkdir(parents=True)
        shutil.copy(ADAPTER, editor)
        shutil.copy(REPO / "tools/e2e/world_unity_check.cs", editor / "WorldUnityCheck.cs")
        modules = ("physics", "imageconversion", "jsonserialize", "ui", "terrain", "animation")
        (game / "Packages" / "manifest.json").write_text(json.dumps({"dependencies": {"com.unity.render-pipelines.universal": got.urp, **{f"com.unity.modules.{m}": "1.0.0" for m in modules}}}), encoding="utf-8")
        log = root / "log.txt"
        run = subprocess.run([got.unity, "-batchmode", "-projectPath", str(game), "-executeMethod", "WorldUnityCheck.Run", "-logFile", str(log), "-bbRoot", str(root), "-bbPython", sys.executable, "-bbScript", str(Path(__file__).resolve())], timeout=1500)
        if got.out:
            out = Path(got.out)
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            for part in ("shots", "facts", "comp"):
                if (root / part).is_dir():
                    shutil.copytree(root / part, out / part)
            if log.is_file():
                shutil.copy(log, out)
        if run.returncode:
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else ["the engine has left no log"]
            wrong = [i for i, line in enumerate(lines) if "error CS" in line or "Exception" in line]
            raise SystemExit("\n".join(lines[wrong[0]:wrong[0] + 25] if wrong else lines[-40:]))
        judge(root)
        print("world_unity_check: all is in its place")


if __name__ == "__main__":
    main()
