"""The animator of a game read without its editor: states, transitions, blend trees and masked layers.

A controller of Unity is a text file. Here it becomes a plain graph the bench plays itself (``ui/bench/graph.mjs``), so
an agent and the owner see how the clips of a game pass into one another while the editor is busy or not installed. The
project of the game is only read.

    graph(controller) → {"schema": "buildbible.motion-graph/1", "name", "parameters", "layers", "clips", "notes"}

A clip is named by its key; ``clips[key]`` tells the file, the clip in it when the file holds several, the frames of it
that play (``frames``, when only a stretch does) and whether the engine starts it over at its end (``loop``). A clip the
bench cannot play stays in its place with the reason in ``gone``: a tree keeps its shape, and nobody takes the state for
an empty one. The rest the bench cannot play stands in ``notes`` in words and never disappears silently.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

SCHEMA = "buildbible.motion-graph/1"
ENDS = (".controller",)
PLAYED = (".glb", ".fbx")
LARGEST = 40 * 1024 * 1024
SKIP = {"library", "temp", "obj", "logs", "build", "builds", "usersettings", ".git", ".vs"}
FAR = SKIP | {"assets", "node_modules", "venv", "site-packages", "__pycache__"}  # no game stands inside these

_HEAD = re.compile(r"^--- !u!(\d+) &(-?\d+)", re.M)
_KEY = re.compile(r"^(\s*)(- )?([^\s:{\[\"'][^:]*|\"(?:[^\"\\]|\\.)*\"|'(?:[^']|'')*'):(?:\s+(.*))?$")
CONTROLLER, STATE, TRANSITION, PASSAGE, MACHINE, TREE, MASK = "91", "1102", "1101", "1109", "1107", "206", "319"
DEEP = 8  # machines inside machines: deeper than that the file goes round in a circle
TYPES = {"1": "float", "3": "int", "4": "bool", "9": "trigger"}
WHEN = {"1": "yes", "2": "no", "3": "over", "4": "under", "6": "is", "7": "not"}
TREES = {"0": "line", "1": "simple", "2": "directional", "3": "cartesian", "4": "direct"}
BREAKS = {"0": "", "1": "from", "2": "to", "3": "from,to", "4": "to,from"}


class NotAController(ValueError):
    """The file is not an animator the bench can read; the text goes to the user as it is."""


# ---- the text of the engine ------------------------------------------------------------------------------------------

def _plain(text: str) -> str:
    """A scalar as text: quotes and escapes taken off."""
    text = text.strip()
    if text[:1] == '"' and text[-1:] == '"' and len(text) > 1:
        body = re.sub(r"\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})", lambda m: chr(int(m[1] or m[2], 16)), text[1:-1])
        return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m[1], m[1]), body)
    if text[:1] == "'" and text[-1:] == "'" and len(text) > 1:
        return text[1:-1].replace("''", "'")
    return text


def _value(text: str) -> Any:
    text = text.strip()
    if text == "[]":
        return []
    if text[:1] == "{" and text[-1:] == "}":
        pairs = (p.partition(":") for p in re.findall(r"[^,{}]+", text))
        return {k.strip(): _plain(v) for k, _, v in pairs if k.strip()}
    return _plain(text)


def _lines(text: str) -> List[Tuple[int, str]]:
    """The lines of one object with how deep each stands. The engine breaks long ones: what goes on is put back."""
    out: List[Tuple[int, str]] = []
    for raw in text.splitlines():
        body = raw.strip()
        if not body or body.startswith(("%", "#")):
            continue
        last = out[-1][1] if out else ""
        cut = last.count("{") > last.count("}") or bool(re.match(r"^(?:- )?[^:]+: \"(?:[^\"\\]|\\.)*$", last))
        if out and (cut or not (_KEY.match(raw) or body == "-" or body.startswith("- "))):
            out[-1] = (out[-1][0], f"{last} {body}")
            continue
        out.append((len(raw) - len(raw.lstrip()), body))
    return out


def _block(lines: List[Tuple[int, str]], at: int, deep: int) -> Tuple[Any, int]:
    """What stands at `deep` from line `at`: a list or a map, and the line after it."""
    if lines[at][1].startswith("-"):
        items: List[Any] = []
        while at < len(lines) and lines[at][0] == deep and lines[at][1].startswith("-"):
            rest = lines[at][1][1:].strip()
            if rest and _KEY.match(rest) and not rest.startswith(("{", "[")):
                # the first key of the item stands on the line of its dash: the others are two places deeper
                lines[at] = (deep + 2, rest)
                item, at = _block(lines, at, deep + 2)
            else:
                item, at = _value(rest), at + 1
            items.append(item)
        return items, at
    out: Dict[str, Any] = {}
    while at < len(lines) and lines[at][0] == deep and not lines[at][1].startswith("- "):
        found = _KEY.match(lines[at][1])
        if not found:
            at += 1
            continue
        key, rest = _plain(found[3]), found[4]
        at += 1
        if rest not in (None, ""):
            out[key] = _value(rest)
        elif at < len(lines) and (lines[at][0] > deep or (lines[at][0] == deep and lines[at][1].startswith("-"))):
            out[key], at = _block(lines, at, lines[at][0])
        else:
            out[key] = ""
    return out, at


def objects(text: str) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """Every object of a text asset: its number in the file → (its class, its fields)."""
    heads = list(_HEAD.finditer(text))
    out = {}
    for n, head in enumerate(heads):
        start = text.index("\n", head.end()) + 1 if "\n" in text[head.end():] else len(text)
        lines = _lines(text[start:heads[n + 1].start() if n + 1 < len(heads) else len(text)])
        if not lines:
            continue
        body, _ = _block(lines, 0, lines[0][0])
        fields = next(iter(body.values()), {}) if isinstance(body, dict) else {}
        out[head[2]] = (head[1], fields if isinstance(fields, dict) else {})
    return out


# ---- the files behind the numbers ------------------------------------------------------------------------------------

def _top(controller: Path) -> Path:
    """The folder with all the assets of the project the controller belongs to; without one — its own folder."""
    for folder in controller.parents:
        if folder.name.lower() == "assets" and (folder.parent / "ProjectSettings").is_dir():
            return folder
    return controller.parent


def _metas(controller: Path) -> Iterator[Path]:
    """Every .meta file, the ones beside the controller first: that is where its clips nearly always are."""
    near, seen = controller.parent, set()
    for top in dict.fromkeys([near, _top(controller)]):
        for folder, inside, files in os.walk(top):
            inside[:] = sorted(d for d in inside if d.lower() not in SKIP and os.path.join(folder, d) not in seen)
            if top != near and Path(folder) == near:
                inside[:] = []
                continue
            seen.add(folder)
            for name in files:
                if name.endswith(".meta"):
                    yield Path(folder, name)


def _files(controller: Path, wanted: set) -> Dict[str, Path]:
    """The assets by the identifiers the controller names them by."""
    out: Dict[str, Path] = {}
    for meta in _metas(controller):
        if len(out) == len(wanted):
            break
        try:
            with open(meta, encoding="utf-8", errors="replace") as text:
                guid = next((line[5:].strip() for line in (text.readline() for _ in range(4)) if line.startswith("guid:")), "")
        except OSError:
            continue
        if guid in wanted:
            out[guid] = meta.with_suffix("")
    return out


_WHOLE = (1 << 64) - 1
_P1, _P2, _P3, _P4, _P5 = 11400714785074694791, 14029467366897019727, 1609587929392839161, 9650029242287828579, 2870177450012600261


def number_of(take: str) -> str:
    """The number the engine gives a clip of a model it imports: xxHash64 of its kind and name, as a signed whole."""
    def roll(x: int, by: int) -> int:
        return ((x << by) | (x >> (64 - by))) & _WHOLE

    def mix(x: int, eight: bytes) -> int:
        return roll((x + int.from_bytes(eight, "little") * _P2) & _WHOLE, 31) * _P1 & _WHOLE

    data = f"Type:AnimationClip->{take}0".encode("utf-8")
    at, size = 0, len(data)
    if size >= 32:
        lanes = [(_P1 + _P2) & _WHOLE, _P2, 0, -_P1 & _WHOLE]
        while at <= size - 32:
            lanes = [mix(x, data[at + 8 * k:at + 8 * k + 8]) for k, x in enumerate(lanes)]
            at += 32
        out = sum(roll(x, by) for x, by in zip(lanes, (1, 7, 12, 18))) & _WHOLE
        for x in lanes:
            out = ((out ^ roll(x * _P2 & _WHOLE, 31) * _P1 & _WHOLE) * _P1 + _P4) & _WHOLE
    else:
        out = _P5
    out = (out + size) & _WHOLE
    while at + 8 <= size:
        out, at = (roll(out ^ mix(0, data[at:at + 8]), 27) * _P1 + _P4) & _WHOLE, at + 8
    if at + 4 <= size:
        out, at = (roll(out ^ (int.from_bytes(data[at:at + 4], "little") * _P1 & _WHOLE), 23) * _P2 + _P3) & _WHOLE, at + 4
    for byte in data[at:]:
        out = roll(out ^ (byte * _P5 & _WHOLE), 11) * _P1 & _WHOLE
    out = (out ^ (out >> 33)) * _P2 & _WHOLE
    out = (out ^ (out >> 29)) * _P3 & _WHOLE
    out ^= out >> 32
    return str(out - (1 << 64) if out >> 63 else out)


def _cuts(asset: Path) -> Dict[str, Dict[str, Any]]:
    """The clips the import settings of a model make of it: number → {name, clip, frames, loop}. Empty — all as in the file."""
    try:
        lines = _lines(Path(f"{asset}.meta").read_text(encoding="utf-8", errors="replace"))
        told, _ = _block(lines, 0, 0) if lines else ({}, 0)
    except OSError:
        return {}
    model = told.get("ModelImporter") if isinstance(told, dict) else None
    if not isinstance(model, dict):
        return {}
    named = {}
    for row in model.get("internalIDToNameTable") or []:
        first = row.get("first") if isinstance(row, dict) else None
        if isinstance(first, dict) and "74" in first:
            named[str(row.get("second", ""))] = str(first["74"])
    out = {}
    for cut in (model.get("animations") or {}).get("clipAnimations") or []:
        name, take = str(cut.get("name", "")), str(cut.get("takeName", ""))
        number = str(cut.get("internalID", "0"))
        number = number if number != "0" else named.get(name) or number_of(take)
        out[number] = {"name": name, "clip": take, "frames": [_num(cut.get("firstFrame")), _num(cut.get("lastFrame"))], "loop": _on(cut.get("loopTime"))}
    return out


def _takes(asset: Path) -> List[str]:
    """The names of the clips in a GLB. A file that is not one has none."""
    try:
        with asset.open("rb") as file:
            head = file.read(20)
            size = int.from_bytes(head[12:16], "little")
            if head[:4] != b"glTF" or head[16:20] != b"JSON" or size > LARGEST:
                return []
            return [str(a.get("name", "")) for a in json.loads(file.read(size)).get("animations") or []]
    except (OSError, ValueError, AttributeError):
        return []


# ---- the graph -------------------------------------------------------------------------------------------------------

def _num(value: Any, instead: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return instead


def _on(value: Any) -> bool:
    return str(value) == "1"


def _meets(when: List[Dict[str, Any]], parameters: Dict[str, Dict[str, Any]]) -> bool:
    """Do the parameters as the animator starts with them open a passage?"""
    asked = {"yes": lambda v, x: bool(v), "no": lambda v, x: not v, "over": lambda v, x: v > x, "under": lambda v, x: v < x, "is": lambda v, x: v == x, "not": lambda v, x: v != x}
    return all(asked[c["is"]](parameters.get(c["param"], {}).get("value", 0), c["value"]) for c in when)


def _ref(value: Any) -> str:
    number = str((value or {}).get("fileID", "0")) if isinstance(value, dict) else "0"
    return "" if number == "0" else number


class _Reader:
    def __init__(self, controller: Path, text: str):
        self.path, self.objects = controller, objects(text)
        self.notes: List[str] = []
        self.clips: Dict[str, Dict[str, Any]] = {}
        self.guids: Dict[Tuple[str, str], str] = {}
        self.cuts: Dict[Path, Dict[str, Dict[str, Any]]] = {}
        self.takes: Dict[Path, List[str]] = {}
        wanted = set(re.findall(r"guid: ([0-9a-f]{32})", text))
        self.files = _files(controller, wanted) if wanted else {}

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def get(self, number: str, kind: str) -> Optional[Dict[str, Any]]:
        found = self.objects.get(number)
        return found[1] if found and found[0] == kind else None

    def motion(self, ref: Any, whose: str) -> Optional[Dict[str, Any]]:
        number = _ref(ref)
        if not number:
            return None
        guid = ref.get("guid")
        if guid:
            return self.clip(guid, number, whose)
        tree = self.get(number, TREE)
        if tree is None:
            return self.gone(whose, f"«{whose}»: движение внутри контроллера не прочиталось")
        kind = TREES.get(str(tree.get("m_BlendType")), "line")
        parts = []
        for child in tree.get("m_Childs") or []:
            inner = self.motion(child.get("m_Motion"), whose)
            if inner is None:
                continue
            place = child.get("m_Position") or {}
            parts.append({"motion": inner, "at": _num(child.get("m_Threshold")) if kind == "line" else [_num(place.get("x")), _num(place.get("y"))],
                          "rate": _num(child.get("m_TimeScale"), 1.0), "offset": _num(child.get("m_CycleOffset")),
                          **({"by": child.get("m_DirectBlendParameter", "")} if kind == "direct" else {})})
            if _on(child.get("m_Mirror")):
                self.note(f"«{whose}»: клип в дереве смешивания играет зеркально — здесь он проверен как есть")
        if not parts:
            return None
        if kind == "line":
            parts.sort(key=lambda p: p["at"])
        return {"blend": kind, "name": str(tree.get("m_Name", "")), "x": tree.get("m_BlendParameter", ""), **({"y": tree.get("m_BlendParameterY", "")} if kind in ("simple", "directional", "cartesian") else {}), "parts": parts}

    def key(self, name: str, told: Dict[str, Any]) -> str:
        while name in self.clips:
            name += "′"
        self.clips[name] = told
        return name

    def gone(self, name: str, why: str, path: str = "") -> Dict[str, Any]:
        self.note(why)
        return {"clip": self.key(name, {"path": path, "loop": False, "gone": why})}

    def clip(self, guid: str, number: str, whose: str) -> Dict[str, Any]:
        if (guid, number) not in self.guids:
            self.guids[guid, number] = self._clip(guid, number, whose)["clip"]
        return {"clip": self.guids[guid, number]}

    def _clip(self, guid: str, number: str, whose: str) -> Dict[str, Any]:
        asset = self.files.get(guid)
        if asset is None:
            return self.gone(whose, f"«{whose}»: файл клипа не нашёлся среди ассетов проекта")
        if asset.suffix.lower() not in PLAYED:
            return self.gone(asset.stem, f"«{asset.name}» — клип в формате {asset.suffix or 'без расширения'}: стенд играет {' и '.join(e[1:].upper() for e in PLAYED)}, этот клип не проверен", str(asset))
        if not asset.is_file():
            return self.gone(asset.stem, f"«{whose}»: файла {asset.name} нет на диске", str(asset))
        if asset.suffix.lower() == ".glb":
            # comes into the engine with every clip set to go round
            takes = self.takes[asset] = self.takes[asset] if asset in self.takes else _takes(asset)
            if len(takes) < 2:
                return {"clip": self.key(asset.stem, {"path": str(asset), "loop": True})}
            named = [t for t in takes if number_of(f"animations/{t}") == number]
            if len(named) != 1:
                return self.gone(f"{asset.stem} {number}", f"«{whose}»: в файле {asset.name} клипов {len(takes)}, и по номеру движка не видно, какой из них играет, — он не проверен", str(asset))
            return {"clip": self.key(named[0], {"path": str(asset), "loop": True, "clip": named[0]})}
        cuts = self.cuts[asset] = self.cuts[asset] if asset in self.cuts else _cuts(asset)
        cut = cuts.get(number)
        if cut:
            return {"clip": self.key(cut["name"], {"path": str(asset), "loop": cut["loop"], "clip": cut["clip"], "frames": cut["frames"]})}
        return {"clip": self.key(asset.stem, {"path": str(asset), "loop": False, "number": number})}

    # ---- passages: a machine inside a machine is entered and left by passages of its own, so one arrow may lead to several states

    @staticmethod
    def when(passage: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [{"param": str(c.get("m_ConditionEvent", "")), "is": WHEN.get(str(c.get("m_ConditionMode")), "yes"), "value": _num(c.get("m_EventTreshold"))} for c in passage.get("m_Conditions") or []]

    def leads(self, passage: Dict[str, Any], up: Tuple[str, ...], deep: int) -> List[Tuple[List[Dict[str, Any]], str]]:
        """The states a passage leads to, in the order they are tried: [(what must hold besides, state)]. `up` — the machines it stands
        in, the outermost first."""
        state, machine = _ref(passage.get("m_DstState")), _ref(passage.get("m_DstStateMachine"))
        if state:
            return [([], state)]
        if machine:
            return self.entry(machine, deep + 1)
        return self.leave(up, deep + 1) if _on(passage.get("m_IsExit")) else []

    def through(self, refs: Any, up: Tuple[str, ...], deep: int) -> List[Tuple[List[Dict[str, Any]], str]]:
        found = [p for p in (self.get(_ref(r), PASSAGE) for r in refs or []) if p and not _on(p.get("m_Mute"))]
        return [(self.when(p) + more, state) for p in [p for p in found if _on(p.get("m_Solo"))] or found for more, state in self.leads(p, up, deep)]

    def entry(self, number: str, deep: int = 0) -> List[Tuple[List[Dict[str, Any]], str]]:
        """Where a machine begins: its passages from the entry in their order, the state it begins with when none is open."""
        machine = self.get(number, MACHINE)
        if machine is None or deep > DEEP:
            return []
        first = _ref(machine.get("m_DefaultState"))
        return self.through(machine.get("m_EntryTransitions"), (number,), deep) + ([([], first)] if first else [])

    def leave(self, up: Tuple[str, ...], deep: int = 0) -> List[Tuple[List[Dict[str, Any]], str]]:
        """Where one goes who leaves the innermost of the machines: by the passages drawn from it in the machine around, else to the
        entry of that one; out of the outermost — to its own entry."""
        if deep > DEEP:
            return []
        if len(up) < 2:
            return self.entry(up[0], deep) if up else []
        rows = (self.get(up[-2], MACHINE) or {}).get("m_StateMachineTransitions")
        own = next((r.get("second") for r in rows if isinstance(r, dict) and _ref(r.get("first")) == up[-1]), None) if isinstance(rows, list) else None
        return self.through(own, up[:-1], deep) + self.entry(up[-2], deep)

    def transition(self, number: str, up: Tuple[str, ...]) -> List[Dict[str, Any]]:
        t = self.get(number, TRANSITION)
        if t is None or _on(t.get("m_Mute")):
            return []
        rest = {"seconds" if _on(t.get("m_HasFixedDuration")) else "share": _num(t.get("m_TransitionDuration")), "offset": _num(t.get("m_TransitionOffset")),
                "exit": _num(t.get("m_ExitTime")) if _on(t.get("m_HasExitTime")) else None}
        more = {"breaks": BREAKS.get(str(t.get("m_InterruptionSource")), ""), "ordered": _on(t.get("m_OrderedInterruption")),
                **({"solo": True} if _on(t.get("m_Solo")) else {}), **({"itself": True} if _on(t.get("m_CanTransitionToSelf")) else {})}
        out, seen = [], set()
        for besides, state in self.leads(t, up, 0):
            if state not in seen or besides:
                out.append({"to": state, **rest, "when": self.when(t) + besides, **more})
            seen.add(state)
            if not besides:
                break  # what stands after an open passage is never tried
        return out

    def transitions(self, refs: Any, up: Tuple[str, ...]) -> List[Dict[str, Any]]:
        made = [t for r in refs or [] for t in self.transition(_ref(r), up)]
        return [t for t in made if t.get("solo")] or made

    def machine(self, number: str, inside: str = "", up: Tuple[str, ...] = ()) -> Dict[str, Any]:
        machine, up = self.get(number, MACHINE) or {}, (*up, number)
        states, any_of = [], self.transitions(machine.get("m_AnyStateTransitions"), up)
        for child in machine.get("m_ChildStates") or []:
            own = _ref(child.get("m_State"))
            state = self.get(own, STATE)
            if state is None:
                continue
            name = str(state.get("m_Name", ""))
            if _on(state.get("m_Mirror")):
                self.note(f"«{name}» играет зеркально — здесь проверено как есть")
            if _on(state.get("m_TimeParameterActive")):
                self.note(f"«{name}»: время ведёт параметр {state.get('m_TimeParameter')} — здесь клип идёт сам")
            states.append({"id": own, "name": name, **({"in": inside} if inside else {}), "motion": self.motion(state.get("m_Motion"), name), "speed": _num(state.get("m_Speed"), 1.0),
                           **({"speedBy": str(state.get("m_SpeedParameter"))} if _on(state.get("m_SpeedParameterActive")) else {}), "offset": _num(state.get("m_CycleOffset")),
                           "defaults": _on(state.get("m_WriteDefaultValues")), "to": self.transitions(state.get("m_Transitions"), up)})
        for child in (machine.get("m_ChildStateMachines") or []) if len(up) <= DEEP else []:
            own = _ref(child.get("m_StateMachine"))
            name = str((self.get(own, MACHINE) or {}).get("m_Name", ""))
            deeper = self.machine(own, f"{inside}/{name}" if inside else name, up)
            states += deeper["states"]
            any_of += deeper["any"]
        return {"states": states, "any": any_of}

    def mask(self, ref: Any) -> Optional[List[str]]:
        """The bones a layer moves, by their last names; None — all of them."""
        number = _ref(ref)
        if not number:
            return None
        found = self.get(number, MASK)
        if found is None and isinstance(ref, dict) and ref.get("guid"):
            asset = self.files.get(ref["guid"])
            inside = objects(asset.read_text(encoding="utf-8", errors="replace")) if asset and asset.is_file() else {}
            found = next((body for kind, body in inside.values() if kind == MASK), None)
        if found is None:
            self.note("маска слоя не прочиталась: слой проверен на всём теле")
            return None
        if not found.get("m_Elements"):
            self.note("маска слоя описана частями тела, а не костями: слой проверен на всём теле")
            return None
        return [str(e.get("m_Path", "")).rsplit("/", 1)[-1] for e in found["m_Elements"] if _num(e.get("m_Weight")) > 0 and e.get("m_Path")]

    def graph(self) -> Dict[str, Any]:
        top = next((body for kind, body in self.objects.values() if kind == CONTROLLER), None)
        if top is None:
            raise NotAController(f"{self.path.name} — не аниматор: нужен файл контроллера движка (.controller), сохранённый текстом")
        parameters = {}
        for p in top.get("m_AnimatorParameters") or []:
            kind = TYPES.get(str(p.get("m_Type")), "float")
            value = _num(p.get("m_DefaultFloat")) if kind == "float" else _num(p.get("m_DefaultInt")) if kind == "int" else _on(p.get("m_DefaultBool"))
            parameters[str(p.get("m_Name", ""))] = {"type": kind, "value": value}
        layers = []
        for n, layer in enumerate(top.get("m_AnimatorLayers") or []):
            name = str(layer.get("m_Name", ""))
            if str(layer.get("m_SyncedLayerIndex", "-1")) != "-1":
                self.note(f"слой «{name}» повторяет другой слой со своими клипами — он не проверен")
                continue
            whole = _ref(layer.get("m_StateMachine"))
            if _on(layer.get("m_BlendingMode")):
                self.note(f"слой «{name}» складывается с нижними: прибавка считается от первого кадра его клипа")
            layers.append({"name": name, "adds": _on(layer.get("m_BlendingMode")), "weight": _num(layer.get("m_DefaultWeight")) if n else 1.0,
                           "mask": self.mask(layer.get("m_Mask")), "first": next((state for when, state in self.entry(whole) if _meets(when, parameters)), ""), **self.machine(whole)})
        if all(c.get("gone") for c in self.clips.values()):
            raise NotAController(f"{self.path.name}: в аниматоре нет ни одного клипа, который стенд может сыграть. {' '.join(self.notes[:3])}".strip())
        return {"schema": SCHEMA, "name": str(top.get("m_Name") or self.path.stem), "parameters": parameters, "layers": layers, "clips": self.clips, "notes": self.notes}


def _games(top: Path, until: float) -> Iterator[Path]:
    """The folders with the assets of a game inside a folder of a project: the engine marks its projects itself."""
    layer = [top]
    for _ in range(5):
        below: List[Path] = []
        for folder in layer:
            if time.monotonic() > until:
                return
            if (folder / "ProjectSettings" / "ProjectVersion.txt").is_file():
                yield folder / "Assets"
                continue
            try:
                with os.scandir(folder) as inside:
                    below += [Path(e.path) for e in inside if e.is_dir(follow_symlinks=False) and e.name.lower() not in FAR and not e.name.startswith(".")]
            except OSError:
                continue
        layer = below


def animators(top: Path, limit: int = 60, seconds: float = 4.0) -> List[Dict[str, Any]]:
    """The animators of the games in a folder: characters first, by the number of their states. A button or a door with one
    state of its own is not a character and is left out."""
    found, until = [], time.monotonic() + seconds
    for game in _games(Path(top), until):
        for folder, inside, files in os.walk(game):
            if time.monotonic() > until:
                break
            inside[:] = [d for d in inside if not d.startswith(".")]
            for name in files:
                if not name.lower().endswith(ENDS):
                    continue
                path = Path(folder, name)
                try:
                    if path.stat().st_size > LARGEST:
                        continue
                    states = path.read_text(encoding="utf-8", errors="replace").count(f"--- !u!{STATE} &")
                    if states > 1:
                        found.append({"path": path.relative_to(top).as_posix(), "name": path.stem, "states": states, "modified": path.stat().st_mtime})
                except OSError:
                    continue
    return sorted(found, key=lambda a: (-a["states"], a["path"].lower()))[:limit]


def graph(controller: Path) -> Dict[str, Any]:
    controller = Path(controller)
    if controller.suffix.lower() == ".overridecontroller":
        raise NotAController(f"{controller.name} только подменяет клипы другого аниматора: дай сам аниматор (.controller)")
    if controller.suffix.lower() not in ENDS:
        raise NotAController(f"{controller.name}: нужен файл контроллера движка (.controller)")
    if controller.stat().st_size > LARGEST:
        raise NotAController(f"{controller.name} больше {LARGEST // 1048576} МБ: это не похоже на аниматор")
    text = controller.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("%YAML"):
        raise NotAController(f"{controller.name} сохранён двоично. В настройках проекта движка нужна запись ассетов текстом")
    return _Reader(controller, text).graph()
