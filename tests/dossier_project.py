"""A small project with cards of every kind the dossier shows: for the tests of the server and for the check in a real browser."""
import json
import struct

from buildbible.onboarding import conveyor_sources as cs
from buildbible.onboarding.route import set_route
from synthetic_media import build_glb, png_bytes, wav_bytes

FILES = {"model": "{card>..}/models/*.glb", "concept": "{card>..}/concept/*.png", "views": "{card>..}/views/*.png",
         "textures": "{card>..}/textures/*.png", "audio": "{card>..}/audio/*.wav"}
DESCRIPTION = {"schema": cs.SCHEMA, "sources": [
    {"id": "heroes", "kind": "character", "files": "data/hero/*.json", "name": ["{card>name}", "{name}"],
     "steps": {"concept": [{"files": "{card>..}/concept/*.png"}], "mesh": [{"files": "{card>..}/models/*.glb"}]},
     "card": {"also": ["{card}"], "key": "{id}", "cover": ["{card>..}/views/front.png"], "fields": {"personality": "card>traits", "height": "card>height", "story": "card>story", "status": "card>status",
              "relations": {"from": "card>relations", "names": {"with": "hero:{value}"}},
              "wear": "card>accessories", **FILES}},
     "row_files": {"wear": ["{card>..}/accessories/{value>id}.*", "{card>..}/accessories/{value>id}/*"]}},
    {"id": "props", "kind": "prop", "cards_only": True, "files": "data/prop/*.json", "name": ["{card>name}", "{id}"],
     "card": {"also": ["{card}"], "key": "{id}", "fields": {"mass": "card>mass", **FILES}}},
    {"id": "tunes", "kind": "sound", "cards_only": True, "files": "data/tune/*.json", "name": ["{card>name}", "{id}"],
     "card": {"also": ["{card}"], "key": "{id}", "fields": {"audio": FILES["audio"]}}},
    {"id": "rooms", "kind": "level", "cards_only": True, "files": "data/room/*.json", "name": "{name}", "card": {"key": "{id}", "fields": {}}},
]}


def project_files():
    """A project with a finished hero, a hero without a skeleton, two props, a melody and a room."""
    png, out = png_bytes(8, 8, lambda x, y: (200, 120, 60)), {}
    for name, card in (("cat", {"name": "Кот", "traits": ["ленивый"], "height": 0.7, "status": "draft", "story": "Живёт в доме. " * 60, "relations": [{"with": "girl", "attitude": "друг"}],
                                "accessories": [{"id": "cap", "name": "Кепка", "details": "красная, с козырьком"}, {"id": "bag", "name": "Рюкзак"}]}),
                       ("girl", {"name": "Аня"})):
        out[f"data/hero/{name}.json"] = {"id": f"hero:{name}", "card": f"art/{name}/card.json"}
        out[f"art/{name}/card.json"] = card
        out.update({f"art/{name}/{rel}": png for rel in ("concept/one.png", "views/front.png", "views/side.png", "views/back.png")})
    out.update({"art/cat/accessories/cap.glb": bare_model(height=.3), "art/cat/accessories/cap/basecolor.png": png, "art/cat/accessories/cap/normal.png": png,
                "art/cat/models/cat.glb": build_glb()[0], "art/cat/audio/meow.wav": wav_bytes(), "art/girl/models/girl.glb": bare_model(),
                "art/girl/textures/girl_basecolor.png": png, "art/girl/textures/girl_normal.png": png,
                "data/prop/cup.json": {"id": "prop:cup", "card": "art/cup/card.json"}, "art/cup/card.json": {"name": "Чашка", "mass": 0.3}, "art/cup/concept/a.png": png,
                "data/prop/jug.json": {"id": "prop:jug", "card": "art/jug/card.json"}, "art/jug/card.json": {"name": "Кувшин"},
                "data/tune/chase.json": {"id": "tune:chase", "card": "art/chase/card.json"}, "art/chase/card.json": {"name": "Погоня"}, "art/chase/audio/chase.wav": wav_bytes(),
                "data/room/k.json": {"id": "room:k", "name": "Кухня"}})
    return {rel: data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode() for rel, data in out.items()}


def bare_model(texture=None, lies=None, **shape):
    """The same figure without bones, shapes of a face and movements; ``shape`` — its ``height`` and ``radius``, ``lies`` — how its picture is laid on it (KHR_texture_transform)."""
    raw = build_glb(texture=texture, **shape)[0]
    size = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + size])
    for key in ("skins", "animations"):
        doc.pop(key)
    for node in doc["nodes"]:
        node.pop("skin", None)
    for mesh in doc["meshes"]:
        mesh.pop("weights", None)
        for part in mesh["primitives"]:
            part.pop("targets", None)
            part["attributes"] = {k: v for k, v in part["attributes"].items() if k not in ("JOINTS_0", "WEIGHTS_0")}
    if lies:
        doc["extensionsUsed"] = ["KHR_texture_transform"]
        doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["extensions"] = {"KHR_texture_transform": lies}
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    rest = raw[20 + size:]
    return b"glTF" + struct.pack("<II", 2, 20 + len(body) + len(rest)) + struct.pack("<II", len(body), 0x4E4F534A) + body + rest


def describe(companion):
    """The way of the project and where its cards are."""
    set_route(companion, "owner", "Игра", ["game"])
    cs.save(companion, DESCRIPTION, "agent:claude")
    cs.sync(companion)
