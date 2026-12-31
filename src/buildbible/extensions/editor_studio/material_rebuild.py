"""Replace a scoped PBR material on an embedded GLB atlas."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
from uuid import uuid4

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field, model_validator
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from typing import Annotated, Literal

from .glb_color_patch import glb_write, read_atlas


Index = Annotated[int, Field(strict=True, ge=0)]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Byte = Annotated[int, Field(strict=True, ge=0, le=255)]
RGB = tuple[Byte, Byte, Byte]
NEIGHBORS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
ChannelName = Literal["baseColor", "roughness", "metallic", "normal", "emission"]
CHANNELS = ("baseColor", "roughness", "metallic", "normal", "emission")
# Atlas slot and byte columns written by each recipe channel.
CHANNEL_SLOT = {
    "baseColor": ("base", (0, 1, 2)), "roughness": ("orm", (1,)), "metallic": ("orm", (2,)),
    "normal": ("normal", (0, 1, 2)), "emission": ("emission", (0, 1, 2)),
}
WRITTEN_SLOTS = ("base", "orm", "normal", "emission")
# Hints that do not change vertex data or triangle order.
PRIMITIVE_EXTENSIONS = {"FB_ngon_encoding", "KHR_materials_variants"}


Vector = Annotated[list[Annotated[float, Field(allow_inf_nan=False)]], Field(min_length=3, max_length=3)]


class FrameCamera(BaseModel, extra="forbid"):
    """An orthographic frame in world units: its centre, its right and up directions and its size."""
    origin: Vector
    right: Vector
    up: Vector
    width: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    height: Annotated[float, Field(gt=0, allow_inf_nan=False)]

    def place(self, points):
        """Frame position of world points (origin at the top left, 0..1) and their distance from the camera."""
        offset = np.asarray(points, dtype=np.float64) - np.asarray(self.origin)
        right, up = np.asarray(self.right, dtype=np.float64), np.asarray(self.up, dtype=np.float64)
        return (.5 + offset @ right / self.width, .5 - offset @ up / self.height, -(offset @ np.cross(right, up)))


class ViewPicture(BaseModel, extra="forbid"):
    """A picture drawn for one camera frame. It is put onto the surface that this camera sees."""
    imageSha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    camera: FrameCamera
    facing: Annotated[float, Field(ge=45, le=85)] = Field(default=72, description=(
        "A surface turned further from the camera than this many degrees keeps its old colour."))
    feather: Annotated[float, Field(ge=0, le=40)] = Field(default=20, description=(
        "Over this many degrees before the facing limit the picture fades into the old colour, so that "
        "pictures made from neighbouring sides meet without a hard line. 0 gives a hard edge."))


SIGNALS = {
    "open": "1 where the surface lies in the open, 0 deep in a recess or under another part",
    "recess": "the opposite of open: 1 in recesses, gaps and under other parts (dirt, shadow)",
    "ridge": "1 along sharp outer edges of the shape, 0 elsewhere (worn paint, chipped edges)",
    "groove": "1 along sharp inner edges of the shape, 0 elsewhere (grime in seams)",
    "thin": "1 where the body behind the surface is thin (flaps, fins, rims), 0 where it is thick",
    "up": "1 where the surface faces up, 0 where it faces sideways or down (dust, rain, light from above)",
    "sourceLight": "the lightness of the colour painted there now, 0 black to 1 white (keep a drawn pattern)",
    "sourceDark": "the opposite of sourceLight: 1 where the colour painted there now is dark",
    "grain": "a fine pattern on the model from 0 to 1, the same across texture cuts (fabric, brushed metal)",
}
# Signals read from the maps a surfaceParts run bakes; the others come from the source or the shape alone.
BAKED_SIGNALS = {"open", "recess", "ridge", "groove", "thin", "up", "grain"}


class Layer(BaseModel, extra="forbid"):
    """One layer over the zone: a mask taken from a signal, shaped by a curve, mixed into chosen channels.

    The mask is 0..1 per texel. Where it is 1 the layer's values replace the zone's, where it is 0 the zone
    keeps its own, in between they mix. Layers apply in order, each over the result of the ones before."""
    by: Literal[tuple(SIGNALS)] = Field(description="Where the mask comes from: " + "; ".join(
        f"{name}: {meaning}" for name, meaning in SIGNALS.items()) + ".")
    curve: Annotated[list[Annotated[list[Annotated[float, Field(ge=0, le=1)]], Field(min_length=2, max_length=2)]],
                     Field(min_length=2, max_length=8)] = Field(default=[[0, 0], [1, 1]], description=(
        "Points [signal, mask] from left to right; between them the mask is drawn straight. [[0.6, 0], [0.8, 1]] keeps "
        "only the strongest part of the signal with a soft edge; [[0, 1], [1, 0]] turns it round."))
    frequency: Annotated[float, Field(gt=0, le=10000, allow_inf_nan=False)] = Field(default=200, description=(
        "For grain: how many stripes of the pattern fit in one model unit."))
    opacity: Unit = 1
    baseColorSrgb: RGB | None = None
    roughness: Unit | None = None
    metallic: Unit | None = None
    emissionSrgb: RGB | None = None
    relief: Annotated[float, Field(ge=-4, le=4)] | None = Field(default=None, description=(
        "Raise (positive) or sink (negative) the surface where the mask is, drawn into the normal map: 1 is a "
        "clear step, 0.3 a faint one. Needs the normal channel."))

    @model_validator(mode="after")
    def does_something(self):
        xs = [point[0] for point in self.curve]
        if xs != sorted(xs):
            raise ValueError("curve points go from left to right: their first numbers must not decrease.")
        if all(getattr(self, name) is None for name in ("baseColorSrgb", "roughness", "metallic", "emissionSrgb", "relief")):
            raise ValueError("A layer needs at least one of baseColorSrgb, roughness, metallic, emissionSrgb, relief.")
        return self

    def mask(self, signal):
        points = np.asarray(self.curve, dtype=np.float64)
        return np.interp(signal, points[:, 0], points[:, 1]) * self.opacity


class MaterialRecipe(BaseModel, extra="forbid"):
    baseColorSrgb: RGB | None = None
    roughness: Unit | None = None
    metallic: Unit | None = None
    emissionSrgb: RGB = (0, 0, 0)
    mapping: Literal["constant", "triplanar", "view"] = "constant"
    picture: ViewPicture | None = None
    frequency: Annotated[float, Field(gt=0, le=10000, allow_inf_nan=False)] = 4
    strength: Unit = 0.05
    seed: Annotated[int, Field(strict=True, ge=0, le=4294967295)] = 0
    layers: Annotated[list[Layer], Field(max_length=8)] = Field(default=[], description=(
        "Masks over the zone that change its channels texel by texel: worn edges, dirt in recesses, a pattern "
        "kept from the old paint, relief. Applied in order over the flat values above. Leave roughness or "
        "metallic unset to lay the layers over what the source has there instead of over one flat value."))


class SourceColor(BaseModel, extra="forbid"):
    """Keep only texels whose source base color is like one of these samples.

    A coloured sample is matched by hue, so its shading does not matter. A sample without colour (white,
    grey, black) is matched by lightness among the texels that have no colour either."""
    colors: Annotated[list[Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]], Field(min_length=1, max_length=16)]
    distance: Annotated[float, Field(gt=0, le=.30)] = .12
    minChroma: Annotated[float, Field(ge=0, lt=1)] = .14
    tone: Annotated[float, Field(gt=0, le=.5)] = Field(default=.18, description=(
        "How far the lightness of a texel may be from a colourless sample, as a share of the full range."))
    fillRim: Annotated[int, Field(ge=0, le=12)] = Field(default=6, description=(
        "Also change faded texels of the same hue that lie within this many texels of the match, such as the "
        "pale edge of a glossy panel. A white trim has no hue and stays. 0 turns it off."))
    fillEnclosed: bool = Field(default=True, description=(
        "Also change washed-out spots that the matching colour surrounds, such as a highlight or a shadow "
        "baked into the panel. Washed-out texels at the edge of the match, such as a white trim, stay."))

    def parsed(self):
        for color in self.colors:
            sample = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float64)
            yield sample, (sample.max() - sample.min()) >= self.minChroma * 255

    def samples(self):
        """The coloured samples, as shares of red, green and blue."""
        for sample, coloured in self.parsed():
            if coloured:
                yield sample / sample.sum()

    def washed(self, rgb):
        """A sample's hue mixed with white, grey or black: between the sample and no colour at all."""
        rgb = rgb.astype(np.float64)
        share = rgb / np.maximum(rgb.sum(-1), 1)[..., None]
        neutral = np.full(3, 1 / 3)
        near = np.zeros(rgb.shape[:-1], dtype=bool)
        for sample in self.samples():
            line = sample - neutral
            along = np.clip(((share - neutral) @ line) / max(line @ line, 1e-12), 0, 1)
            # Tighter than a hue match: skin next to a green panel must not pass as its highlight.
            near |= ((share - neutral - along[..., None] * line) ** 2).sum(-1) <= (.6 * self.distance) ** 2
        return near

    def tinted(self, rgb):
        """A faded version of a sample that still shows its hue: between the sample and no colour, but not colourless."""
        rgb = rgb.astype(np.float64)
        share = rgb / np.maximum(rgb.sum(-1), 1)[..., None]
        neutral = np.full(3, 1 / 3)
        near = np.zeros(rgb.shape[:-1], dtype=bool)
        for sample in self.samples():
            line = sample - neutral
            along = ((share - neutral) @ line) / max(line @ line, 1e-12)
            off = ((share - neutral - np.clip(along, 0, 1)[..., None] * line) ** 2).sum(-1)
            near |= (along >= .25) & (off <= (.6 * self.distance) ** 2)
        return near & (rgb.sum(-1) > 0)

    def matches(self, rgb):
        """Compare hue by the share of red, green and blue, so shading does not matter."""
        rgb = rgb.astype(np.float64)
        total = rgb.sum(-1)
        share = rgb / np.maximum(total, 1)[..., None]
        strong = (rgb.max(-1) - rgb.min(-1)) >= self.minChroma * 255
        near = np.zeros(rgb.shape[:-1], dtype=bool)
        for sample in self.samples():
            near |= ((share - sample) ** 2).sum(-1) <= self.distance ** 2
        found = strong & near & (total > 0)
        for sample, coloured in self.parsed():
            if not coloured:
                found |= ~strong & (np.abs(rgb.mean(-1) - sample.mean()) <= self.tone * 255)
        return found


class Outline(FrameCamera):
    """A closed line drawn on an orthographic frame. Only texels whose surface lies inside it change."""
    polygon: Annotated[list[Annotated[list[Annotated[float, Field(ge=0, le=1)]], Field(min_length=2, max_length=2)]],
                       Field(min_length=3, max_length=128)]

    def contains(self, points):
        """Frame position of world points, origin at the top left, tested against the polygon."""
        x, y, _ = self.place(points)
        inside = np.zeros(len(points), dtype=bool)
        corners = np.asarray(self.polygon)
        for (ax, ay), (bx, by) in zip(corners, np.roll(corners, 1, axis=0)):
            crosses = (ay > y) != (by > y)
            with np.errstate(divide="ignore", invalid="ignore"):
                inside ^= crosses & (x < ax + (y - ay) * (bx - ax) / (by - ay))
        return inside


class Where(BaseModel, extra="forbid"):
    """A condition in the space of the model. Only texels whose surface meets it change.

    It is measured on the shape, so it does not depend on what is painted there now and gives the same
    answer every time. The model is taken to stand upright (+Y up) and to face +Z."""
    box: Annotated[list[Annotated[list[float | None], Field(min_length=3, max_length=3)]], Field(min_length=2, max_length=2)] | None = Field(
        default=None, description=(
            "Two corners [[x, y, z], [x, y, z]] in model units: the surface between them. null leaves that side open, "
            "for example [[null, 0.74, null], [null, null, null]] is everything above 0.74."))
    looks: Literal["front", "back", "plus_x", "minus_x", "top", "bottom"] | None = Field(
        default=None, description="Only surface that faces this way.")
    within: Annotated[float, Field(ge=5, le=175)] = Field(
        default=60, description="How far the surface may be turned from `looks`, in degrees.")

    @model_validator(mode="after")
    def some_condition(self):
        if self.box is None and self.looks is None:
            raise ValueError("where needs box, looks or both.")
        if self.box is not None and any(a is not None and b is not None and a > b for a, b in zip(*self.box)):
            raise ValueError("In where.box the first corner holds the lower numbers and the second the higher ones.")
        return self

    def holds(self, points, normals):
        keep = np.ones(len(points), dtype=bool)
        if self.box is not None:
            for axis, (low, high) in enumerate(zip(*self.box)):
                if low is not None:
                    keep &= points[:, axis] >= low
                if high is not None:
                    keep &= points[:, axis] <= high
        if self.looks is not None:
            way = np.array({"front": (0, 0, 1), "back": (0, 0, -1), "plus_x": (1, 0, 0), "minus_x": (-1, 0, 0),
                            "top": (0, 1, 0), "bottom": (0, -1, 0)}[self.looks], dtype=np.float64)
            length = np.maximum(np.linalg.norm(normals, axis=1), 1e-20)
            keep &= (normals @ way) / length >= np.cos(np.radians(self.within))
        return keep


class MaterialRegion(BaseModel, extra="forbid"):
    mesh: Index
    primitive: Index
    triangles: Annotated[list[Index], Field(min_length=1)]
    material: MaterialRecipe
    onlySourceColor: SourceColor | None = None
    outline: Outline | None = None
    # One condition, or several: a texel changes when it meets any of them.
    where: Where | Annotated[list[Where], Field(min_length=1, max_length=8)] | None = None
    channels: Annotated[list[ChannelName], Field(
        min_length=1, max_length=5,
        description="Channels to replace. Omit to replace all five. Unlisted channels keep their source bytes.",
    )] | None = None

    @model_validator(mode="after")
    def validate_channels(self):
        active = self.active
        if len(set(active)) != len(active):
            raise ValueError("List each channel once.")
        if (self.material.mapping == "view") != (self.material.picture is not None):
            raise ValueError("mapping view needs material.picture, and a picture needs mapping view.")
        for channel, field in (("baseColor", "baseColorSrgb"), ("roughness", "roughness"), ("metallic", "metallic")):
            if channel == "baseColor" and self.material.picture is not None:
                continue
            # Roughness and metallic without a value keep the source and take only the layers' changes.
            if channel != "baseColor" and any(getattr(layer, field) is not None for layer in self.material.layers):
                continue
            if channel in active and getattr(self.material, field) is None:
                raise ValueError(
                    f"Channel {channel} needs material.{field}. Next step: supply the value or remove the channel.")
        for layer in self.material.layers:
            for channel, field in (("baseColor", "baseColorSrgb"), ("roughness", "roughness"), ("metallic", "metallic"),
                                   ("emission", "emissionSrgb"), ("normal", "relief")):
                if getattr(layer, field) is not None and channel not in active:
                    raise ValueError(f"A layer sets {field}, but channel {channel} is not written. "
                                     f"Next step: add {channel} to channels or drop {field} from the layer.")
        return self

    @property
    def active(self):
        return CHANNELS if self.channels is None else tuple(self.channels)


class RebuildRecipe(BaseModel, extra="forbid"):
    sourceSha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    regions: Annotated[list[MaterialRegion], Field(min_length=1, max_length=128)]
    atlasSize: Annotated[int, Field(strict=True, ge=32, le=4096)] = 1024
    padding: Annotated[int, Field(strict=True, ge=0, le=8)] = 8
    keepSha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = Field(default=None, description=(
        "An atlas-sized grey picture: where it is white the base colour stays, where it is black it is replaced, "
        "in between the two are mixed. A chain of pictures from several sides uses it to leave what is already painted."))
    edgePolicy: Literal["protect", "paint"] | None = Field(default=None, description=(
        "protect (default): leave a selected texel unchanged when it touches another UV island that is not selected. "
        "paint: write every texel owned by the selection alone."))


SLOTS = {
    "base": ("pbrMetallicRoughness", "baseColorTexture"),
    "orm": ("pbrMetallicRoughness", "metallicRoughnessTexture"),
    "normal": (None, "normalTexture"),
    "emission": (None, "emissiveTexture"),
    "ao": (None, "occlusionTexture"),
}


def read_source(raw):
    if len(raw) < 28:
        raise ValueError("Expected an embedded GLB 2.0.")
    magic, version, length, json_size, json_type = struct.unpack_from("<4s4I", raw)
    if (magic, version, length, json_type) != (b"glTF", 2, len(raw), 0x4E4F534A):
        raise ValueError("Expected an embedded GLB 2.0.")
    if json_size + 28 > len(raw):
        raise ValueError("Truncated GLB JSON.")
    bin_size, bin_type = struct.unpack_from("<2I", raw, 20 + json_size)
    if bin_type != 0x004E4942 or 28 + json_size + bin_size != len(raw):
        raise ValueError("Expected a single embedded GLB BIN chunk.")
    doc = json.loads(raw[20:20 + json_size])
    buffers = doc.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("External buffers are unsupported.")
    binary = bytearray(raw[28 + json_size:])
    if not 0 <= len(binary) - buffers[0]["byteLength"] <= 3:
        raise ValueError("Invalid embedded buffer length.")
    return doc, binary


def drop_unused_images(doc, binary):
    """Remove textures and images that no material uses, with their bytes.

    A draft keeps the image it replaced. Along a chain of drafts these would pile up, so the ones a source
    already carries unused are dropped before new ones are added. A source without unused images is not touched.
    Returns the number of bytes freed.
    """
    used = set()

    def walk(value, inside_texture_slot=False):
        if isinstance(value, dict):
            if inside_texture_slot and isinstance(value.get("index"), int):
                used.add(value["index"])
            for key, item in value.items():
                walk(item, key.endswith("Texture"))
        elif isinstance(value, list):
            for item in value:
                walk(item, inside_texture_slot)

    walk(doc.get("materials", []))
    textures = doc.get("textures", [])
    if len(used) == len(textures) or not textures:
        return 0
    if doc.get("extensionsUsed") and any("texture" in name.lower() or "basisu" in name.lower() or "webp" in name.lower()
                                         for name in doc["extensionsUsed"]):
        return 0                                        # other places may name textures; leave such files alone
    keep_texture = sorted(used)
    texture_map = {old: new for new, old in enumerate(keep_texture)}
    images = doc.get("images", [])
    keep_image = sorted({textures[index]["source"] for index in keep_texture if "source" in textures[index]})
    image_map = {old: new for new, old in enumerate(keep_image)}
    views = doc["bufferViews"]
    dead_views = {images[index]["bufferView"] for index in range(len(images))
                  if index not in image_map and "bufferView" in images[index]}
    dead_views -= {image["bufferView"] for index, image in enumerate(images) if index in image_map and "bufferView" in image}
    dead_views -= {item["bufferView"] for item in doc.get("accessors", []) if "bufferView" in item}
    keep_view = [index for index in range(len(views)) if index not in dead_views]
    view_map = {old: new for new, old in enumerate(keep_view)}
    packed = bytearray()
    for index in keep_view:
        view = views[index]
        packed.extend(bytes((-len(packed)) % 4))
        start = view.get("byteOffset", 0)
        data = bytes(binary[start:start + view["byteLength"]])
        view["byteOffset"] = len(packed)
        packed.extend(data)
    freed = len(binary) - len(packed)

    def remap(value, inside_texture_slot=False):
        if isinstance(value, dict):
            if inside_texture_slot and isinstance(value.get("index"), int):
                value["index"] = texture_map[value["index"]]
            for key, item in value.items():
                remap(item, key.endswith("Texture"))
        elif isinstance(value, list):
            for item in value:
                remap(item, inside_texture_slot)

    remap(doc.get("materials", []))
    doc["textures"] = [textures[index] for index in keep_texture]
    for texture in doc["textures"]:
        if "source" in texture:
            texture["source"] = image_map[texture["source"]]
    doc["images"] = [images[index] for index in keep_image]
    for item in (*doc["images"], *doc.get("accessors", [])):
        if "bufferView" in item:
            item["bufferView"] = view_map[item["bufferView"]]
    doc["bufferViews"] = [views[index] for index in keep_view]
    binary[:] = packed
    return freed


def accessor(doc, binary, index, kind, widths):
    spec = doc["accessors"][index]
    component = spec["componentType"]
    if (spec["type"] != kind or component not in widths or "sparse" in spec
            or spec.get("normalized") or spec.get("extensions")):
        raise ValueError("Expected a dense float mesh and unsigned triangle indices.")
    view = doc["bufferViews"][spec["bufferView"]]
    if view["buffer"] != 0 or view.get("extensions"):
        raise ValueError("Compressed or external mesh buffers are unsupported.")
    dtype = np.dtype(widths[component])
    columns = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[kind]
    row = columns * dtype.itemsize
    stride = view.get("byteStride", row)
    offset = spec.get("byteOffset", 0)
    start = view.get("byteOffset", 0)
    count = spec["count"]
    if (count < 1 or stride < row or offset < 0 or start < 0
            or offset + stride * (count - 1) + row > view["byteLength"]
            or start + view["byteLength"] > len(binary)):
        raise ValueError("Invalid mesh accessor bounds.")
    values = np.ndarray((count, columns), dtype=dtype, buffer=binary,
                        offset=start + offset, strides=(stride, dtype.itemsize))
    if not np.isfinite(values).all():
        raise ValueError("Nonfinite vertex data.")
    return values.copy()


def mesh_data(doc, binary, primitive):
    if primitive.get("mode", 4) != 4 or set(primitive.get("extensions", {})) - PRIMITIVE_EXTENSIONS:
        raise ValueError("Only uncompressed TRIANGLES primitives are supported for atlas ownership.")
    attr = primitive["attributes"]
    if "TEXCOORD_0" not in attr:
        raise ValueError("The selected material needs UV0; unwrap and re-bake first.")
    uv = accessor(doc, binary, attr["TEXCOORD_0"], "VEC2", {5126: "<f4"})
    pos = accessor(doc, binary, attr["POSITION"], "VEC3", {5126: "<f4"})
    normals = accessor(doc, binary, attr["NORMAL"], "VEC3", {5126: "<f4"}) if "NORMAL" in attr else None
    indices = accessor(doc, binary, primitive["indices"], "SCALAR",
                       {5121: "u1", 5123: "<u2", 5125: "<u4"}).ravel() if "indices" in primitive else np.arange(len(pos))
    if (len(pos) != len(uv) or (normals is not None and len(normals) != len(pos))
            or len(indices) % 3 or indices.max() >= len(pos) or np.any((uv < 0) | (uv > 1))):
        raise ValueError("Invalid mesh attributes or UV0 repeats outside the unit tile.")
    return uv, pos, normals, indices.reshape(-1, 3)


def placements(doc):
    """World matrix of the first node that shows each mesh, as the viewer places it."""
    nodes = doc.get("nodes", [])
    parent = {child: index for index, node in enumerate(nodes) for child in node.get("children", [])}

    def local(node):
        if "matrix" in node:
            return np.asarray(node["matrix"], np.float64).reshape(4, 4).T
        x, y, z, w = node.get("rotation", [0, 0, 0, 1])
        matrix = np.eye(4)
        matrix[:3, :3] = np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * node.get("scale", [1, 1, 1])
        matrix[:3, 3] = node.get("translation", [0, 0, 0])
        return matrix

    placed = {}
    for index, node in enumerate(nodes):
        if "mesh" not in node or node["mesh"] in placed:
            continue
        matrix, at = local(node), index
        while at in parent:
            at = parent[at]
            matrix = local(nodes[at]) @ matrix
        placed[node["mesh"]] = matrix
    return placed


def nearest_surface(doc, binary, camera, size=1024):
    """Distance from the camera to the nearest surface of the whole model at every pixel of its frame."""
    placed = placements(doc)
    depth = np.full((size, size), np.inf)
    for mesh_index, mesh in enumerate(doc["meshes"]):
        for primitive in mesh["primitives"]:
            if primitive.get("mode", 4) != 4 or "POSITION" not in primitive["attributes"]:
                continue
            pos = accessor(doc, binary, primitive["attributes"]["POSITION"], "VEC3", {5126: "<f4"}).astype(np.float64)
            if mesh_index in placed:
                pos = pos @ placed[mesh_index][:3, :3].T + placed[mesh_index][:3, 3]
            indices = accessor(doc, binary, primitive["indices"], "SCALAR", {5121: "u1", 5123: "<u2", 5125: "<u4"}
                               ).ravel() if "indices" in primitive else np.arange(len(pos))
            x, y, z = camera.place(pos)
            x, y = x * size, y * size
            for a, b, c in indices.reshape(-1, 3):
                x0, x1 = int(max(0, np.floor(min(x[a], x[b], x[c])))), int(min(size - 1, np.ceil(max(x[a], x[b], x[c]))))
                y0, y1 = int(max(0, np.floor(min(y[a], y[b], y[c])))), int(min(size - 1, np.ceil(max(y[a], y[b], y[c]))))
                if x0 > x1 or y0 > y1:
                    continue
                det = (y[b] - y[c]) * (x[a] - x[c]) + (x[c] - x[b]) * (y[a] - y[c])
                if abs(det) < 1e-12:
                    continue
                px, py = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
                u = ((y[b] - y[c]) * (px - x[c]) + (x[c] - x[b]) * (py - y[c])) / det
                v = ((y[c] - y[a]) * (px - x[c]) + (x[a] - x[c]) * (py - y[c])) / det
                w = 1 - u - v
                inside = (u >= -1e-3) & (v >= -1e-3) & (w >= -1e-3)
                box = depth[y0:y1 + 1, x0:x1 + 1]
                box[inside] = np.minimum(box[inside], (u * z[a] + v * z[b] + w * z[c])[inside])
    return depth


def picture_samples(picture, image, depth, points, normals):
    """Colour of the picture at world points, whether its camera sees each of them, and how strongly it counts."""
    x, y, z = picture.camera.place(points)
    size = depth.shape[0]
    column, row = np.clip((x * size).astype(int), 0, size - 1), np.clip((y * size).astype(int), 0, size - 1)
    toward = np.cross(picture.camera.right, picture.camera.up)
    length = np.maximum(np.linalg.norm(normals, axis=1), 1e-20)
    turn = (normals @ toward) / length
    facing = turn >= np.cos(np.radians(picture.facing))
    # Full strength while the surface looks at the camera, fading to nothing at the facing limit.
    soft = np.cos(np.radians(picture.facing - picture.feather))
    strength = np.clip((turn - np.cos(np.radians(picture.facing))) / max(soft - np.cos(np.radians(picture.facing)), 1e-9), 0, 1)
    strength = strength * strength * (3 - 2 * strength) if picture.feather else np.ones_like(turn)
    # The surface may lie one pixel of slope behind the nearest sample of its own triangle.
    slack = 2 * max(picture.camera.width, picture.camera.height) / size
    seen = (x >= 0) & (x < 1) & (y >= 0) & (y < 1) & facing & (z <= depth[row, column] + slack)
    height, width = image.shape[:2]
    fx, fy = np.clip(x * width - .5, 0, width - 1), np.clip(y * height - .5, 0, height - 1)
    x0, y0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    tx, ty = (fx - x0)[:, None], (fy - y0)[:, None]
    corners = (image[y0, x0], image[y0, x1], image[y1, x0], image[y1, x1])
    shares = ((1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty)
    if image.shape[2] == 4:
        # Unusable pixels have no say in the colour, and a point that only they surround is not seen.
        shares = tuple(share * (corner[:, 3:] / 255) for share, corner in zip(shares, corners))
    total = sum(shares)
    color = sum(share * corner[:, :3] for share, corner in zip(shares, corners)) / np.maximum(total, 1e-9)
    seen &= total[:, 0] > .5
    return np.rint(color).astype(np.uint8), seen, np.where(seen, strength * np.clip(total[:, 0], 0, 1), 0)


def enclosed(selected, matched, washed):
    """Washed-out spots inside the selection whose border is the matching colour almost all the way round."""
    spots, count = ndimage.label(selected & ~matched & washed, structure=np.ones((3, 3)))
    if not count:
        return np.zeros_like(selected)
    ring = ndimage.grey_dilation(spots, size=3)
    border = (spots == 0) & (ring > 0)
    around = np.bincount(ring[border], minlength=count + 1)
    friendly = np.bincount(ring[border & matched], minlength=count + 1)
    size = np.bincount(spots.ravel(), minlength=count + 1)
    # A highlight is a small blob closed in on all sides. A trim between two panels is long and open at its ends.
    keep = (friendly >= .9 * np.maximum(around, 1)) & (around > 0) & (size <= .02 * max(int(matched.sum()), 1))
    keep[0] = False
    return keep[spots]


def uv_charts(uv, triangles):
    """Label each triangle with its UV island: triangles that share a UV point belong together."""
    _, welded = np.unique(uv, axis=0, return_inverse=True)
    corners = welded.ravel()[triangles]
    rows = np.concatenate((corners[:, 0], corners[:, 1]))
    cols = np.concatenate((corners[:, 1], corners[:, 2]))
    size = int(corners.max()) + 1
    graph = coo_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(size, size))
    _, labels = connected_components(graph, directed=False)
    return labels[corners[:, 0]]


def rasterise(x, y, depth, size, perspective=False):
    """Which face each pixel of a square frame shows, and where on that face the pixel lies.

    x, y: the corners of every face in pixels, origin at the top left; depth: their distance from the
    camera. Returns the face under each pixel (-1 for none), the weights of its three corners there, and
    the distance. The nearest face wins."""
    shown = np.full((size, size), -1, np.int32)
    weights = np.zeros((size, size, 3), np.float32)
    nearest = np.full((size, size), np.inf)
    for face in range(len(x)):
        fx, fy, fz = x[face], y[face], depth[face]
        x0, x1 = max(0, int(np.ceil(fx.min() - .5))), min(size - 1, int(np.floor(fx.max() - .5)))
        y0, y1 = max(0, int(np.ceil(fy.min() - .5))), min(size - 1, int(np.floor(fy.max() - .5)))
        area = (fx[1] - fx[0]) * (fy[2] - fy[0]) - (fy[1] - fy[0]) * (fx[2] - fx[0])
        if x0 > x1 or y0 > y1 or abs(area) < 1e-12 or (perspective and fz.min() <= 0):
            continue
        px, py = np.meshgrid(np.arange(x0, x1 + 1) + .5, np.arange(y0, y1 + 1) + .5)
        w1 = ((px - fx[0]) * (fy[2] - fy[0]) - (py - fy[0]) * (fx[2] - fx[0])) / area
        w2 = ((fx[1] - fx[0]) * (py - fy[0]) - (fy[1] - fy[0]) * (px - fx[0])) / area
        inside = (w1 >= 0) & (w2 >= 0) & (w1 + w2 <= 1)
        share = np.stack([1 - w1 - w2, w1, w2], -1)
        if perspective:
            share = share / fz
            total = share.sum(-1)
            z = 1 / np.where(inside, total, 1)
            share = share / np.where(inside, total, 1)[..., None]
        else:
            z = share @ fz
        window = nearest[y0:y1 + 1, x0:x1 + 1]
        front = inside & (z < window)
        if front.any():
            window[front] = z[front]
            shown[y0:y1 + 1, x0:x1 + 1][front] = face
            weights[y0:y1 + 1, x0:x1 + 1][front] = share[front]
    return shown, weights, nearest


def footprints(uv, width, height):
    """Return pixel-center samples in glTF's top-left texture convention."""
    vertices = uv.astype(np.float64) * (width, height)
    p0, p1, p2 = vertices
    a, b = p1 - p0, p2 - p0
    area = a[0] * b[1] - a[1] * b[0]
    if abs(area) < 1e-12:
        return None
    x0, y0 = np.maximum(0, np.ceil(vertices.min(0) - .5)).astype(int)
    x1, y1 = np.minimum((width - 1, height - 1), np.floor(vertices.max(0) - .5)).astype(int)
    if x0 > x1 or y0 > y1:
        return None
    y, x = np.ogrid[y0:y1 + 1, x0:x1 + 1]
    px, py = x + .5 - p0[0], y + .5 - p0[1]
    u = (px * b[1] - py * b[0]) / area
    v = (a[0] * py - a[1] * px) / area
    w = 1 - u - v
    rows, cols = np.nonzero((w >= -1e-9) & (u >= -1e-9) & (v >= -1e-9))
    return (rows + y0, cols + x0, np.column_stack((w[rows, cols], u[rows, cols], v[rows, cols])))


def material_samples(recipe, points, normals):
    color = np.broadcast_to(recipe.baseColorSrgb, points.shape)
    if recipe.mapping == "constant":
        return color
    # A smooth, anisotropic pattern on each of the three object-space planes.
    # The same position and normal always give the same result across UV charts.
    rng = np.random.default_rng(recipe.seed)
    phase = rng.uniform(0, 2 * np.pi, (3, 2))
    sample = points * (recipe.frequency * 2 * np.pi)
    planes = np.empty_like(points)
    for axis, (along, across) in enumerate(((1, 2), (2, 0), (0, 1))):
        brush = sample[:, along] + 0.17 * sample[:, across]
        grain = 2.63 * sample[:, along] - 0.31 * sample[:, across]
        planes[:, axis] = .72 * np.sin(brush + phase[axis, 0]) + .28 * np.sin(grain + phase[axis, 1])
    weights = np.abs(normals) ** 4
    total = weights.sum(1, keepdims=True)
    if np.any(total == 0):
        raise ValueError("Cannot evaluate triplanar detail with zero normals.")
    variation = (planes * (weights / total)).sum(1)
    return np.rint(np.clip(color + (variation * recipe.strength * 255)[:, None], 0, 255)).astype(np.uint8)


def slot_parent(material, key):
    parent, _ = SLOTS[key]
    return material if parent is None else material.setdefault(parent, {})


def srgb(value):
    value = np.asarray(value, dtype=float)
    return np.where(value <= .0031308, value * 12.92, 1.055 * value ** (1 / 2.4) - .055)


def linear(value):
    value = np.asarray(value, dtype=float)
    return np.where(value <= .04045, value / 12.92, ((value + .055) / 1.055) ** 2.4)


def under_factor(bytes_srgb, factor, what):
    """Texel bytes that show the requested sRGB color once the renderer multiplies by a linear factor."""
    factor = np.asarray(factor, dtype=float)
    if np.all(factor == 1):
        return bytes_srgb
    wanted = linear(np.asarray(bytes_srgb, dtype=float) / 255)
    reach = np.broadcast_to(factor, wanted.shape)
    if np.any(wanted > reach + 1e-9):
        limit = np.rint(srgb(factor) * 255).astype(int).tolist()
        raise ValueError(
            f"Requested {what} is brighter than the material factor allows. "
            f"Next step: request sRGB values up to {limit} for this material.")
    scaled = np.divide(wanted, reach, out=np.zeros_like(wanted), where=reach > 0)
    return np.rint(np.clip(srgb(scaled), 0, 1) * 255).astype(np.uint8)


def scalar_under_factor(value, factor, what):
    if factor == 1:
        return round(value * 255)
    if value > factor + 1e-9:
        raise ValueError(
            f"Requested {what} {value:g} exceeds the material factor {factor:g} that multiplies this texture. "
            f"Next step: request {what} up to {factor:g}.")
    return round(value / factor * 255) if factor else 0


def load_maps(doc, binary, material, size, slots):
    """Decode the maps that will be rewritten and keep every other slot bound to its source image."""
    pbr = material.setdefault("pbrMetallicRoughness", {})
    factors = {
        "base": list(pbr.get("baseColorFactor", [1, 1, 1, 1])),
        "emission": list(material.get("emissiveFactor", [0, 0, 0])),
        "metallic": pbr.get("metallicFactor", 1), "roughness": pbr.get("roughnessFactor", 1),
    }
    refs = {key: slot_parent(material, key).get(name) for key, (_, name) in SLOTS.items()}
    read = [key for key in SLOTS if refs[key] and (key in slots or key == "base" or (key == "ao" and "orm" in slots))]
    samplers, maps, encodings = {}, {}, {}
    for key in read:
        ref = refs[key]
        texture = doc["textures"][ref["index"]]
        if ref.get("texCoord", 0) != 0 or ref.get("extensions") or texture.get("extensions"):
            raise ValueError(f"{key}: only UV0 without texture transforms or extensions is supported.")
        image = doc["images"][texture["source"]]
        view = doc["bufferViews"][image["bufferView"]]
        if view.get("buffer") != 0 or image.get("extensions") or view.get("extensions"):
            raise ValueError("Only uncompressed, embedded source images are supported.")
        samplers[key] = texture.get("sampler")
        maps[key] = read_atlas(doc, binary, ref)
        encodings[key] = image.get("mimeType")
        height, width = maps[key].shape[:2]
        if min(width, height) < 1 or max(width, height) > 4096:
            raise ValueError(
                f"The {key} atlas is {width}x{height}. Supported atlas size is at most 4096 pixels per axis. "
                "Next step: export the model with maps downscaled to 4096, then inspect the new GLB.")
    if "ao" in maps and "orm" in maps:
        if samplers["ao"] != samplers["orm"]:
            raise ValueError("AO and ORM use different samplers; they cannot be packed without a sampling change.")
        if maps["ao"].shape[:2] != maps["orm"].shape[:2]:
            raise ValueError(
                "AO and roughness/metallic maps have different resolutions. "
                "Next step: leave roughness and metallic out of channels, or re-bake AO to the ORM size first.")
    home = maps["base"].shape[:2] if "base" in maps else next(
        (maps[key].shape[:2] for key in read), (size, size))
    # A map that did not exist starts from the material factor, and that factor then becomes 1.
    defaults = {
        "base": [*srgb(factors["base"][:3]), factors["base"][3]],
        "orm": [1, factors["roughness"], factors["metallic"], 1],
        "normal": [128 / 255, 128 / 255, 1, 1],
        "emission": [*srgb(factors["emission"]), 1],
        "ao": [1, 1, 1, 1],
    }
    created = []
    for key in (*slots, *(["ao"] if "orm" in slots else [])):
        if key in maps:
            continue
        shape = maps["ao"].shape[:2] if key == "orm" and "ao" in maps else (
            maps["orm"].shape[:2] if key == "ao" else home)
        maps[key] = np.broadcast_to(np.rint(np.asarray(defaults[key]) * 255).astype(np.uint8), (*shape, 4)).copy()
        created.append(key)
    if "orm" in slots:
        maps["orm"][..., 0] = maps.pop("ao")[..., 0]
        samplers["orm"] = samplers.get("orm", samplers.get("ao"))
    if "base" not in slots:
        maps.pop("base", None)
    # Legacy save order: maps that existed in the source come first.
    order = [key for key in WRITTEN_SLOTS if key in slots and key not in created]
    order += [key for key in WRITTEN_SLOTS if key in slots and key in created]
    if "base" in created:
        factors["base"] = [1, 1, 1, 1]
    if "emission" in created:
        factors["emission"] = [1, 1, 1]
    if "orm" in created:
        factors["metallic"] = factors["roughness"] = 1
    return maps, samplers, refs, factors, order, home, encodings


def region_lookup(doc, regions):
    selected = {}
    materials = set()
    for group, region in enumerate(regions, 1):
        primitive = doc["meshes"][region.mesh]["primitives"][region.primitive]
        materials.add(primitive.get("material"))
        lookup = selected.setdefault((region.mesh, region.primitive), {})
        for triangle in region.triangles:
            if triangle in lookup:
                raise ValueError("A triangle belongs to more than one recipe, or was listed twice.")
            lookup[triangle] = group
    if None in materials or len(materials) != 1:
        raise ValueError(
            "One transaction requires one existing material assignment. Next step: send one request per material.")
    target = materials.pop()
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            variants = primitive.get("extensions", {}).get("KHR_materials_variants", {})
            if any(mapping["material"] == target for mapping in variants.get("mappings", [])):
                raise ValueError("The selected material also appears in a material variant.")
    return target, selected


def material_primitives(doc, binary, material_index, selected):
    """Decode every primitive of the material once. Ownership is then tested at each atlas size."""
    parts, offset, placed = [], 0, placements(doc)
    for mesh_index, mesh in enumerate(doc["meshes"]):
        for primitive_index, primitive in enumerate(mesh["primitives"]):
            if primitive.get("material") != material_index:
                continue
            scope = selected.get((mesh_index, primitive_index), {})
            uv, pos, normals, triangles = mesh_data(doc, binary, primitive)
            if scope and max(scope) >= len(triangles):
                raise ValueError("A selected triangle index is outside its primitive.")
            groups = np.zeros(len(triangles), dtype=np.int16)
            if scope:
                groups[np.fromiter(scope, dtype=np.int64, count=len(scope))] = np.fromiter(
                    scope.values(), dtype=np.int16, count=len(scope))
            charts = uv_charts(uv, triangles) + offset
            offset = int(charts.max()) + 1
            parts.append((uv, pos, normals, triangles, groups, charts, placed.get(mesh_index)))
    return parts


def ownership(parts, recipe, width, height, base_factor, paint_base, pictures=None):
    """Classify the texels of one atlas size. Only the returned owners > 0 may change."""
    group = np.zeros((height, width), dtype=np.int16)
    target_chart = np.zeros((height, width), dtype=np.int32)
    protected = np.zeros((height, width), dtype=np.int32)
    mixed = np.zeros((height, width), dtype=bool)
    paint = np.zeros((height, width, 3), dtype=np.uint8) if paint_base else None
    paints = [region.material if "baseColor" in region.active else None for region in recipe.regions]
    outlines = [region.outline for region in recipe.regions]
    wheres = [region.where if isinstance(region.where, list) or region.where is None else [region.where] for region in recipe.regions]
    elsewhere = np.zeros((height, width), dtype=bool)
    outside = np.zeros((height, width), dtype=bool)
    unseen = np.zeros((height, width), dtype=bool)
    blend = np.ones((height, width), dtype=np.float32) if pictures else None
    stacked = subtexel = 0
    for uv, pos, normals, triangles, groups, charts, placed in parts:
        for triangle, vertices in enumerate(triangles):
            chart = int(charts[triangle]) + 1
            hit = footprints(uv[vertices], width, height)
            if hit is None or not len(hit[0]):
                if groups[triangle]:
                    subtexel += 1
                    continue
                # A collar smaller than a texel still samples the texels around it.
                bounds = uv[vertices].astype(float) * (width, height)
                x0, y0 = np.maximum(0, np.floor(bounds.min(0)).astype(int) - 1)
                x1, y1 = np.minimum((width, height), np.ceil(bounds.max(0)).astype(int) + 1)
                box = protected[y0:y1, x0:x1]
                box[box == 0] = chart
                mixed[y0:y1, x0:x1] = True
                continue
            yy, xx, weights = hit
            if not groups[triangle]:
                current = protected[yy, xx]
                mixed[yy, xx] |= (current != 0) & (current != chart)
                protected[yy, xx] = np.where(current == 0, chart, current)
                continue
            fresh = group[yy, xx] == 0
            stacked += int(np.count_nonzero(~fresh & (weights.min(axis=1) > 1e-8)))
            yy, xx, weights = yy[fresh], xx[fresh], weights[fresh]
            group[yy, xx] = groups[triangle]
            target_chart[yy, xx] = chart
            material = paints[groups[triangle] - 1]
            points = pos[vertices]
            outline = outlines[groups[triangle] - 1]
            if outline is not None:
                world = weights @ points.astype(np.float64)
                if placed is not None:
                    world = world @ placed[:3, :3].T + placed[:3, 3]
                beyond = ~outline.contains(world)
                outside[yy[beyond], xx[beyond]] = True
            where = wheres[groups[triangle] - 1]
            if where is not None:
                world = weights @ points.astype(np.float64)
                faces = (weights @ normals[vertices].astype(np.float64) if normals is not None else
                         np.broadcast_to(np.cross(points[1] - points[0], points[2] - points[0]).astype(np.float64), world.shape))
                if placed is not None:
                    world, faces = world @ placed[:3, :3].T + placed[:3, 3], faces @ placed[:3, :3].T
                beyond = ~np.any([condition.holds(world, faces) for condition in where], axis=0)
                elsewhere[yy[beyond], xx[beyond]] = True
            if paint is None or material is None:
                continue
            normal = (weights @ normals[vertices] if normals is not None
                      else np.broadcast_to(np.cross(points[1] - points[0], points[2] - points[0]), (len(yy), 3)))
            if material.picture is not None:
                image, depth = pictures[material.picture.imageSha256]
                world = weights @ points.astype(np.float64)
                flat = np.broadcast_to(np.cross(points[1] - points[0], points[2] - points[0]).astype(np.float64), world.shape)
                if placed is not None:
                    world, flat = world @ placed[:3, :3].T + placed[:3, 3], flat @ placed[:3, :3].T
                color, seen, strength = picture_samples(material.picture, image, depth, world, flat)
                unseen[yy[~seen], xx[~seen]] = True
                blend[yy, xx] = strength
                paint[yy, xx] = under_factor(color, base_factor[:3], "base color")
                continue
            paint[yy, xx] = under_factor(material_samples(material, weights @ points, normal),
                                         base_factor[:3], "base color")
    target = group > 0
    contested = target & (protected != 0)
    candidates = target & ~contested
    guard = np.zeros_like(target)
    # The default glTF repeat boundary is checked too. This is conservative for clamp samplers.
    near = np.pad(protected, 1, mode="wrap")
    near_mixed = np.pad(mixed, 1, mode="wrap")
    for dy, dx in NEIGHBORS:
        window = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        other = near[window]
        guard |= candidates & (other != 0) & ((other != target_chart) | near_mixed[window])
    writable = candidates if recipe.edgePolicy == "paint" else candidates & ~guard
    # A selected face outside the drawn outline keeps its texels; padding must not cross into them.
    cut = writable & outside
    writable &= ~outside
    # The same for a selected face that does not meet the condition in space.
    apart = writable & elsewhere
    writable &= ~elsewhere
    # Where the camera of a picture does not see the surface, there is nothing to put on it.
    hidden = writable & unseen
    writable &= ~unseen
    counts = {
        "coveredTexels": int(target.sum()), "protectedTexels": int((protected != 0).sum()),
        "contestedTexels": int(contested.sum()), "guardTexels": int(guard.sum()),
        "writtenTexels": int(writable.sum()), "stackedTexels": stacked, "subtexelTriangles": subtexel,
        **({"outlineExcludedTexels": int(cut.sum())} if any(outlines) else {}),
        **({"whereExcludedTexels": int(apart.sum())} if any(wheres) else {}),
        **({"unseenTexels": int(hidden.sum())} if pictures else {}),
    }
    owners = np.where(writable, group, np.where(target | (protected != 0), -1, 0)).astype(np.int16)
    if blend is not None and paint is not None:
        # The strength travels with the colour: the fourth channel says how much of the picture to take.
        paint = np.dstack([paint, np.rint(blend * 255).astype(np.uint8)])
    return owners, paint, counts


def signals(names, shape, baked, source):
    """The masks' raw signals over an atlas of this shape, 0..1 each, only those named."""
    height, width = shape
    found = {}

    def fit(array):
        rows = np.arange(height) * array.shape[0] // height
        cols = np.arange(width) * array.shape[1] // width
        return array[rows[:, None], cols[None, :]]

    for name in names:
        if name in BAKED_SIGNALS and baked is None:
            raise ValueError(f"The layer signal {name} is read from the maps a surfaceParts run bakes. Next step: "
                             "take the selection from a surfaceParts run of this model (its directory holds mesh_maps.npz).")
        if name in ("open", "recess"):
            value = fit(baked["openness"]).astype(np.float64) / 255
            found[name] = value if name == "open" else 1 - value
        elif name in ("ridge", "groove"):
            curve = fit(baked["curvature"]).astype(np.float64)
            found[name] = np.clip((curve - 128) / 127 if name == "ridge" else (128 - curve) / 128, 0, 1) * (curve > 0)
        elif name == "thin":
            found[name] = 1 - fit(baked["thickness"]).astype(np.float64) / 255
        elif name == "up":
            found[name] = np.clip(fit(baked["normal"])[..., 1].astype(np.float64), 0, 1)
        elif name in ("sourceLight", "sourceDark"):
            if source is None:
                raise ValueError("The layer signal sourceLight needs a base colour texture on this material.")
            # CIELAB lightness from the luminance of the sRGB colour.
            lum = linear(fit(source)[..., :3].astype(np.float64) / 255) @ np.array([.2126729, .7151522, .0721750])
            light = np.clip((116 * np.where(lum > .008856, np.cbrt(lum), 7.787 * lum + 16 / 116) - 16) / 100, 0, 1)
            found[name] = light if name == "sourceLight" else 1 - light
    return found


def grain(position, normal, frequency, seed):
    """A fine pattern of the model's surface: the same smooth stripes as triplanar detail, 0..1."""
    rng = np.random.default_rng(seed)
    phase = rng.uniform(0, 2 * np.pi, (3, 2))
    sample = position.astype(np.float64) * (frequency * 2 * np.pi)
    planes = np.empty(position.shape, np.float64)
    for axis, (along, across) in enumerate(((1, 2), (2, 0), (0, 1))):
        planes[..., axis] = (.72 * np.sin(sample[..., along] + .17 * sample[..., across] + phase[axis, 0])
                             + .28 * np.sin(2.63 * sample[..., along] - .31 * sample[..., across] + phase[axis, 1]))
    weights = np.abs(normal.astype(np.float64)) ** 4
    weights /= np.maximum(weights.sum(-1, keepdims=True), 1e-20)
    return np.clip((planes * weights).sum(-1) * .5 + .5, 0, 1)


def layer_masks(recipe, shape, baked, source):
    """For every region with layers: its masks over the atlas, one per layer, in order."""
    names = {layer.by for region in recipe.regions for layer in region.material.layers if layer.by != "grain"}
    found = signals(names, shape, baked, source)
    masks = {}
    for group, region in enumerate(recipe.regions, 1):
        for layer in region.material.layers:
            if layer.by == "grain":
                if baked is None:
                    signals({"grain"}, shape, None, None)
                rows = np.arange(shape[0]) * baked["position"].shape[0] // shape[0]
                cols = np.arange(shape[1]) * baked["position"].shape[1] // shape[1]
                value = grain(baked["position"][rows[:, None], cols[None, :]], baked["normal"][rows[:, None], cols[None, :]],
                              layer.frequency, region.material.seed)
            else:
                value = found[layer.by]
            masks.setdefault(group, []).append(layer.mask(value).astype(np.float32))
    return masks


def relief_normals(height_map):
    """Tangent-space normals (glTF: +X right, +Y up in the image) from a height map, on the given groups' texels."""
    smooth = ndimage.gaussian_filter(height_map, 1.0)
    dy, dx = np.gradient(smooth)
    # Up in the image is towards the first row, so the slope up is minus the slope along the rows.
    normal = np.dstack([-dx, dy, np.ones_like(dx)])
    normal /= np.linalg.norm(normal, axis=2, keepdims=True)
    return np.rint((normal * .5 + .5) * 255).astype(np.uint8)


def bleed(maps, owners, radius, columns=None):
    """Extend colors one ring at a time without crossing another region's guard."""
    columns = columns or {key: (slice(1, 3) if key == "orm" else slice(0, 3)) for key in maps}
    for _ in range(radius):
        padded = np.pad(owners, 1)
        candidates = np.zeros_like(owners)
        offset_y = np.zeros_like(owners, dtype=np.int8)
        offset_x = np.zeros_like(offset_y)
        height, width = owners.shape
        for dy, dx in NEIGHBORS:
            adjacent = padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
            blocked = (adjacent < 0) | ((adjacent > 0) & (candidates != 0) & (adjacent != candidates))
            new = (candidates == 0) & (adjacent > 0)
            candidates[new], offset_y[new], offset_x[new] = adjacent[new], dy, dx
            candidates[blocked] = -1
        owners[(owners == 0) & (candidates < 0)] = -1
        y, x = np.nonzero((owners == 0) & (candidates > 0))
        if not len(y):
            break
        ys, xs = y + offset_y[y, x], x + offset_x[y, x]
        for key, channels in columns.items():
            maps[key][y, x, channels] = maps[key][ys, xs, channels]
        owners[y, x] = candidates[y, x]


def padding_window(owners, radius):
    """The part of the atlas that padding can reach. The rest is neither read nor written."""
    rows, cols = np.nonzero(owners > 0)
    if not len(rows):
        return None
    reach = radius + 1
    return (slice(max(0, rows.min() - reach), rows.max() + reach + 1),
            slice(max(0, cols.min() - reach), cols.max() + reach + 1))


def paint_atlases(recipe, maps, shape, owners, paint, factors, changed, masks=None):
    """Write the selected channels on writable texels of every map of this size, then pad them.

    masks: for regions with layers, one 0..1 mask per layer over this atlas; the layers mix their values in."""
    regions = recipe.regions
    masks = masks or {}
    relief = None
    if any(layer.relief for group in masks for layer in regions[group - 1].material.layers):
        relief = np.zeros(shape, np.float64)
        for group, own in masks.items():
            for layer, mask in zip(regions[group - 1].material.layers, own):
                if layer.relief:
                    # 1 makes a step two texels high: a sharp mask edge leans the surface by about 60 degrees.
                    relief += np.where(owners == group, mask * layer.relief * 2, 0)
        bent = relief_normals(relief)
    table = {
        "roughness": [(0,)] + [(scalar_under_factor(r.material.roughness, factors["roughness"], "roughness"),)
                               if "roughness" in r.active and r.material.roughness is not None else (0,) for r in regions],
        "metallic": [(0,)] + [(scalar_under_factor(r.material.metallic, factors["metallic"], "metallic"),)
                              if "metallic" in r.active and r.material.metallic is not None else (0,) for r in regions],
        "normal": [(128, 128, 255)] * (len(regions) + 1),
        "emission": [(0, 0, 0)] + [tuple(int(v) for v in np.ravel(under_factor(
            np.asarray(r.material.emissionSrgb, dtype=np.uint8), factors["emission"], "emission")))
            if "emission" in r.active else (0, 0, 0) for r in regions],
    }
    passes = {}
    for channel in CHANNELS:
        slot, columns = CHANNEL_SLOT[channel]
        if slot not in maps or maps[slot].shape[:2] != shape:
            continue
        active = np.array([False] + [channel in region.active for region in regions])
        if not active.any():
            continue
        yy, xx = np.nonzero(active[np.maximum(owners, 0)])
        new = paint[yy, xx] if channel == "baseColor" else np.asarray(table[channel], dtype=np.uint8)[owners[yy, xx]]
        atlas = maps[slot]
        if channel in ("roughness", "metallic"):
            # A region that sets no value keeps what the source has there; its layers change it from that.
            keep = np.array([False] + [getattr(r.material, channel) is None for r in regions])[owners[yy, xx]]
            if keep.any():
                new = new.copy()
                new[keep] = atlas[yy[keep][:, None], xx[keep][:, None], np.asarray(columns)[None, :]]
        if masks:
            new = layered(channel, new, yy, xx, owners, regions, masks, factors, relief is not None and bent, atlas)
        if channel == "baseColor" and new.shape[1] == 4:
            share = new[:, 3:].astype(np.float64) / 255
            old = atlas[yy[:, None], xx[:, None], np.asarray(columns)[None, :]].astype(np.float64)
            new = np.rint(old + share * (new[:, :3] - old)).astype(np.uint8)
        different = np.any(atlas[yy[:, None], xx[:, None], np.asarray(columns)[None, :]] != new, axis=1)
        marks = changed.setdefault(slot, np.zeros(shape, dtype=bool))
        marks[yy[different], xx[different]] = True
        atlas[yy[:, None], xx[:, None], np.asarray(columns)[None, :]] = new
        passes.setdefault(active.tobytes(), (active, {}))[1].setdefault(slot, []).extend(columns)
    padded = 0
    if not recipe.padding:
        return padded
    for active, slots in passes.values():
        # For these channels, a region that does not write them is a neighbour to protect.
        scoped = np.where((owners > 0) & ~active[np.maximum(owners, 0)], -1, owners).astype(np.int16)
        window = padding_window(scoped, recipe.padding)
        if window is None:
            continue
        local = scoped[window].copy()
        before = int((local > 0).sum())
        columns = {slot: slice(min(cols), max(cols) + 1) for slot, cols in slots.items()}
        bleed({slot: maps[slot][window] for slot in slots}, local, recipe.padding, columns)
        padded = max(padded, int((local > 0).sum()) - before)
    return padded


def layered(channel, new, yy, xx, owners, regions, masks, factors, bent, atlas):
    """Mix each region's layers into the values of one channel, texel by texel.

    Relief is laid over the relief the normal map already has there (both slopes add), so drawn detail stays."""
    new = new.astype(np.float64)
    field = {"baseColor": "baseColorSrgb", "roughness": "roughness", "metallic": "metallic", "emission": "emissionSrgb"}.get(channel)
    for group, own in masks.items():
        inside = owners[yy, xx] == group
        if not inside.any():
            continue
        if channel == "normal":
            if any(layer.relief for layer in regions[group - 1].material.layers):
                old = atlas[yy[inside], xx[inside], :3].astype(np.float64) / 127.5 - 1
                add = bent[yy[inside], xx[inside]].astype(np.float64) / 127.5 - 1
                both = np.column_stack([old[:, :2] + add[:, :2], old[:, 2] * add[:, 2]])
                both /= np.maximum(np.linalg.norm(both, axis=1, keepdims=True), 1e-20)
                new[inside, :3] = np.rint((both * .5 + .5) * 255)
            continue
        for layer, mask in zip(regions[group - 1].material.layers, own):
            value = getattr(layer, field)
            if value is None:
                continue
            if channel == "baseColor":
                target = under_factor(np.asarray(value, dtype=np.uint8), factors["base"][:3], "base color")
            elif channel == "emission":
                target = under_factor(np.asarray(value, dtype=np.uint8), factors["emission"], "emission")
            else:
                target = np.asarray([scalar_under_factor(value, factors[channel], channel)])
            share = mask[yy[inside], xx[inside]].astype(np.float64)[:, None]
            width = len(np.ravel(target))
            new[inside, :width] += share * (np.asarray(target, dtype=np.float64)[None, :] - new[inside, :width])
    return np.rint(np.clip(new, 0, 255)).astype(np.uint8)


def save_atlas(doc, binary, path, atlas, sampler):
    Image.fromarray(atlas).save(path)
    data = path.read_bytes()
    binary.extend(bytes((-len(binary)) % 4))
    views = doc["bufferViews"]
    images = doc.setdefault("images", [])
    textures = doc.setdefault("textures", [])
    images.append({"bufferView": len(views), "mimeType": "image/png", "name": path.stem})
    views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
    texture = {"source": len(images) - 1}
    if sampler is not None:
        texture["sampler"] = sampler
    textures.append(texture)
    binary.extend(data)
    return {"index": len(textures) - 1}


def kept_factor(value, neutral):
    """A factor that scales an existing texture stays. A neutral one is written in its plain form."""
    return neutral if np.all(np.asarray(value, dtype=float) == 1) else value


def scope_warnings(recipe, report, order, encodings):
    warnings = ["Padding covers only its configured texel radius; deep mip levels were not validated."]
    if report["contestedTexels"]:
        warnings.append(
            f"{report['contestedTexels']} selected texels are shared with unselected faces and were left unchanged.")
    if report["guardTexels"]:
        warnings.append(
            f"{report['guardTexels']} selected texels touch another UV island that is not selected. "
            + ("They were painted because edgePolicy is paint." if recipe.edgePolicy == "paint"
               else "They were left unchanged. Use edgePolicy \"paint\" to cover them."))
    if report.get("colorExcludedTexels"):
        warnings.append(
            f"{report['colorExcludedTexels']} selected texels have another source color and were left unchanged.")
    if report.get("rimFilledTexels"):
        warnings.append(
            f"{report['rimFilledTexels']} faded texels of the same hue next to the match were changed too "
            "(the pale edge of the panel). Set fillRim 0 to keep them.")
    if report.get("enclosedFilledTexels"):
        warnings.append(
            f"{report['enclosedFilledTexels']} washed-out texels surrounded by the matching color were changed too "
            "(baked highlights or shadows). Set fillEnclosed false to keep them.")
    if report.get("unseenTexels"):
        warnings.append(
            f"{report['unseenTexels']} selected texels are turned away from the picture's camera or covered by another "
            "part and were left unchanged. Make a picture from another side to cover them.")
    if report.get("outlineExcludedTexels"):
        warnings.append(
            f"{report['outlineExcludedTexels']} texels of the selected faces lie outside the drawn outline and were left unchanged.")
    if report.get("whereExcludedTexels"):
        warnings.append(
            f"{report['whereExcludedTexels']} texels of the selected faces do not meet `where` and were left unchanged.")
    if report["subtexelTriangles"]:
        warnings.append(
            f"{report['subtexelTriangles']} selected triangles are smaller than a texel "
            "and take their color from neighbouring texels.")
    if report["stackedTexels"]:
        warnings.append(
            f"{report['stackedTexels']} texels are used by more than one selected face. The first face set their color.")
    lossy = [key for key in order if encodings.get(key) not in (None, "image/png")]
    if lossy:
        warnings.append(
            "Source maps " + ", ".join(lossy) + " were lossy images. Their untouched texels are stored losslessly as decoded here.")
    return warnings


def rebuild_material(raw, recipe, output, images=None, baked=None):
    """Publish the candidate, atlases, mask and receipt as one revision directory.

    images holds the bytes of every picture a region puts onto the surface, by SHA-256."""
    if sha256(raw).hexdigest() != recipe.sourceSha256:
        raise ValueError(
            "The input GLB differs from the requested revision. "
            "Next step: inspect the model again and use its current SHA-256.")
    if output.exists():
        raise FileExistsError(f"Revision already exists: {output}")
    doc, binary = read_source(raw)
    drop_unused_images(doc, binary)
    index, selected = region_lookup(doc, recipe.regions)
    material = doc["materials"][index]
    if material.get("extensions"):
        raise ValueError("Extended shading on the selected material is unsupported.")
    slots = [key for key in WRITTEN_SLOTS
             if any(CHANNEL_SLOT[channel][0] == key for region in recipe.regions for channel in region.active)]
    maps, samplers, refs, factors, order, home, encodings = load_maps(doc, binary, material, recipe.atlasSize, slots)
    filtering = any(region.onlySourceColor for region in recipe.regions)
    source_base = (maps["base"].copy() if "base" in maps else read_atlas(doc, binary, refs["base"])
                   ) if filtering and refs["base"] else None
    parts = material_primitives(doc, binary, index, selected)
    pictures = {}
    for region in recipe.regions:
        picture = region.material.picture
        if picture is None or picture.imageSha256 in pictures:
            continue
        data = (images or {}).get(picture.imageSha256)
        if data is None or sha256(data).hexdigest() != picture.imageSha256:
            raise ValueError(
                "The picture named by the recipe was not supplied or has other bytes. "
                "Next step: pass the generation it came from again.")
        with Image.open(BytesIO(data)) as opened:
            # A fourth channel says where the picture may be used; a picture without one is usable everywhere.
            pictures[picture.imageSha256] = (np.asarray(opened.convert("RGBA")).astype(np.float64),
                                             nearest_surface(doc, binary, picture.camera))
    keep = None
    if recipe.keepSha256 is not None:
        data = (images or {}).get(recipe.keepSha256)
        if data is None or sha256(data).hexdigest() != recipe.keepSha256:
            raise ValueError("The keep mask named by the recipe was not supplied or has other bytes.")
        with Image.open(BytesIO(data)) as opened:
            keep = np.asarray(opened.convert("L")).astype(np.float64) / 255
    paint_base = any("baseColor" in region.active for region in recipe.regions)
    layered_regions = any(region.material.layers for region in recipe.regions)
    if layered_regions and baked is not None and baked.get("sha256") not in (None, sha256(raw).hexdigest()):
        raise ValueError("The baked maps were made from another revision of this GLB. "
                         "Next step: run surfaceParts on this model and take the selection from that run.")
    layer_source = (read_atlas(doc, binary, refs["base"]) if refs["base"] else None) if layered_regions else None
    changed, report, mask, padded, strength = {}, None, None, 0, None
    for shape in dict.fromkeys([home, *(maps[key].shape[:2] for key in order)]):
        owners, paint, counts = ownership(
            parts, recipe, shape[1], shape[0], factors["base"],
            paint_base and "base" in maps and maps["base"].shape[:2] == shape, pictures)
        if not counts["writtenTexels"] and counts.get("unseenTexels"):
            raise ValueError(
                "The camera of the picture sees none of the selected surface. "
                "Next step: make the picture for the view in which the surface was selected.")
        if not counts["writtenTexels"] and counts.get("whereExcludedTexels"):
            raise ValueError(
                "No texel of the selected faces meets `where`. Next step: read `centre`, `box` and `faces_look` of the "
                "piece or zone in parts.json (or ask surfacePoint for a spot on it) and set the box and `looks` from those.")
        if not counts["writtenTexels"] and counts.get("outlineExcludedTexels"):
            raise ValueError(
                "No texel of the selected faces lies inside the drawn outline. "
                "Next step: inspect again and draw the polygon over the surface in the selection frame.")
        if not counts["writtenTexels"]:
            raise ValueError(
                f"No texel of the {shape[1]}x{shape[0]} atlas belongs to the selection alone: "
                f"{counts['coveredTexels']} covered, {counts['contestedTexels']} shared with unselected faces, "
                f"{counts['guardTexels']} touching other UV islands. "
                "Next step: select a larger area, or repeat with edgePolicy \"paint\" if only island borders block it.")
        filtered = filled = rimmed = 0
        for group, region in enumerate(recipe.regions, 1):
            if region.onlySourceColor is None:
                continue
            if source_base is None:
                raise ValueError("onlySourceColor needs a base color texture on this material.")
            rows = np.arange(shape[0]) * source_base.shape[0] // shape[0]
            cols = np.arange(shape[1]) * source_base.shape[1] // shape[1]
            source = source_base[rows[:, None], cols[None, :], :3]
            chosen = owners == group
            matched = chosen & region.onlySourceColor.matches(source)
            if region.onlySourceColor.fillRim:
                # The faded rim grows outwards from the match one texel at a time and never leaves the selection.
                faded = chosen & region.onlySourceColor.tinted(source)
                grown = matched.copy()
                for _ in range(region.onlySourceColor.fillRim):
                    grown |= ndimage.binary_dilation(grown, structure=np.ones((3, 3))) & faded
                rimmed += int((grown & ~matched).sum())
                matched = grown
            if region.onlySourceColor.fillEnclosed:
                spots = enclosed(chosen, matched, region.onlySourceColor.washed(source))
                filled += int(spots.sum())
                matched |= spots
            other = chosen & ~matched
            filtered += int(other.sum())
            # A texel of another color is a neighbour to protect: padding must not cross it.
            owners[other] = -1
        if filtering:
            counts["colorExcludedTexels"] = filtered
            counts["enclosedFilledTexels"] = filled
            counts["rimFilledTexels"] = rimmed
        counts["writtenTexels"] -= filtered
        if not counts["writtenTexels"]:
            raise ValueError(
                "No selected texel has the requested source color. "
                "Next step: take the hex color from the albedo frame of the surface, or raise distance up to 0.30.")
        if shape == home:
            report, mask = counts, owners > 0
        if paint is not None and (keep is not None or paint.shape[2] == 4):
            # How much of the new colour each texel takes: the picture's own strength, less what must be kept.
            share = paint[..., 3].astype(np.float64) / 255 if paint.shape[2] == 4 else np.ones(shape)
            if keep is not None:
                rows = np.arange(shape[0]) * keep.shape[0] // shape[0]
                cols = np.arange(shape[1]) * keep.shape[1] // shape[1]
                share = share * (1 - keep[rows[:, None], cols[None, :]])
            paint = np.dstack([paint[..., :3], np.rint(share * 255).astype(np.uint8)])
            if shape == home:
                strength = np.where(owners > 0, share, 0)
        masks = layer_masks(recipe, shape, baked, layer_source) if layered_regions else None
        padded = max(padded, paint_atlases(recipe, maps, shape, owners, paint, factors, changed, masks))
    def receipt(candidate_sha, mask_sha):
        return {
            "schemaVersion": 1, "operation": "materialRebuild",
            "recipe": recipe.model_dump(mode="json", exclude_none=True),
            "candidateSha256": candidate_sha, "materialIndex": index,
            "maskSha256": mask_sha,
            "atlas": [mask.shape[1], mask.shape[0]], "targetTexels": report["writtenTexels"],
            "protectedTexels": report["protectedTexels"], "paddingTexels": padded,
            "changedSelectedTexels": {
                **{key: int(changed[key].sum()) if key in changed else 0 for key in WRITTEN_SLOTS}, "ao": 0},
            "scope": {key: report[key] for key in (
                "coveredTexels", "contestedTexels", "guardTexels", "stackedTexels", "subtexelTriangles",
                "colorExcludedTexels", "enclosedFilledTexels", "rimFilledTexels", "outlineExcludedTexels", "whereExcludedTexels",
                "unseenTexels") if key in report},
            "selectedTriangles": sum(len(region.triangles) for region in recipe.regions),
            "writtenMaps": order,
            "keptMaps": [key for key in SLOTS if key not in order and not (key == "ao" and "orm" in order)],
            "warnings": scope_warnings(recipe, report, order, encodings),
        }

    extras = {} if strength is None else {"strength.png": np.rint(strength * 255).astype(np.uint8)}
    return publish(output, doc, binary, material, maps, samplers, refs, factors, order, mask, receipt, extras)


def publish(output, doc, binary, material, maps, samplers, refs, factors, order, mask, receipt, extras=None):
    """Bind the new atlases to the material and write candidate, atlases, mask and receipt as one directory.

    extras are further grey pictures to keep next to them, by file name."""
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = output.with_name(".material-rebuild-" + uuid4().hex)
    stage.mkdir()
    try:
        for key in order:
            ref = save_atlas(doc, binary, stage / (key + ".png"), maps[key], samplers.get(key))
            if key == "normal" and (refs[key] or {}).get("scale", 1) != 1:
                ref["scale"] = refs[key]["scale"]
            slot_parent(material, key)[SLOTS[key][1]] = ref
            if key == "orm":
                occlusion = {"index": ref["index"]}
                if (refs["ao"] or {}).get("strength", 1) != 1:
                    occlusion["strength"] = refs["ao"]["strength"]
                material["occlusionTexture"] = occlusion
        pbr = material["pbrMetallicRoughness"]
        if "base" in order:
            pbr["baseColorFactor"] = kept_factor(factors["base"], [1, 1, 1, 1])
        if "orm" in order:
            pbr.update(metallicFactor=kept_factor(factors["metallic"], 1),
                       roughnessFactor=kept_factor(factors["roughness"], 1))
        if "emission" in order:
            material["emissiveFactor"] = kept_factor(factors["emission"], [1, 1, 1])
        candidate = stage / "candidate.glb"
        glb_write(candidate, doc, binary)
        mask_file = stage / "mask.png"
        Image.fromarray(mask.astype(np.uint8) * 255).save(mask_file)
        for name, picture in (extras or {}).items():
            Image.fromarray(picture).save(stage / name)
        result = receipt(sha256(candidate.read_bytes()).hexdigest(), sha256(mask_file.read_bytes()).hexdigest())
        (stage / "receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        stage.rename(output)
    finally:
        if stage.exists():
            for file in stage.iterdir():
                file.unlink()
            stage.rmdir()
    return result
