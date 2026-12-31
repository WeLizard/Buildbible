"""Compatibility evidence for a frozen pose on an archived GLB."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from typing import BinaryIO

from ...onboarding.inspect_gltf import GltfError, _local, _read_document


def _inverse_bind(stream: BinaryIO, doc: dict, binary: tuple[int, int] | None,
                  skin: dict, count: int) -> str:
    if "inverseBindMatrices" not in skin:
        return "identity"
    access = doc["accessors"][skin["inverseBindMatrices"]]
    view = doc["bufferViews"][access["bufferView"]]
    stride = view.get("byteStride", 64)
    if (binary is None or view["buffer"] != 0 or access["componentType"] != 5126
            or access["type"] != "MAT4" or access["count"] != count or "sparse" in access
            or not 64 <= stride <= 252):
        raise ValueError("Неподдерживаемые обратные матрицы привязки")
    offset, length = binary
    view_offset = view.get("byteOffset", 0)
    local = access.get("byteOffset", 0)
    end = local + (count - 1) * stride + 64
    if not (0 <= local and end <= view["byteLength"] and 0 <= view_offset
            and view_offset + end <= length):
        raise ValueError("Матрицы привязки выходят за пределы данных модели")
    digest = sha256()
    for joint in range(count):
        stream.seek(offset + view_offset + local + joint * stride)
        row = stream.read(64)
        if len(row) != 64:
            raise ValueError("Матрицы привязки обрезаны")
        digest.update(row)
    return digest.hexdigest()


def binding_fingerprint(file: Path, size: int) -> str:
    """Same indexed bindings, rest transforms and morph channels, independent of geometry weights."""
    try:
        with file.open("rb") as stream:
            header = stream.read(12)
            if len(header) != 12 or int.from_bytes(header[8:12], "little") != size:
                raise ValueError("Длина файла GLB не совпадает с объявленной")
            stream.seek(0)
            doc, format_, binary = _read_document(stream, size)
            if format_ != "glb" or any(
                "uri" in entry and not str(entry["uri"]).startswith("data:")
                for kind in ("buffers", "images") for entry in doc.get(kind, [])
            ):
                raise ValueError("Для повторного просмотра нужен GLB со встроенными ресурсами")
            nodes = doc.get("nodes", [])
            meshes = doc.get("meshes", [])
            parents = {}
            for index, node in enumerate(nodes):
                for child in node.get("children", []):
                    if child in parents or not 0 <= child < len(nodes):
                        raise ValueError("Некорректная иерархия модели")
                    parents[child] = index

            relevant = set()
            skins = []
            for skin in doc.get("skins", []):
                joints = skin["joints"]
                if not joints or len(set(joints)) != len(joints):
                    raise ValueError("Некорректные кости привязки")
                if any(type(joint) is not int or not 0 <= joint < len(nodes) for joint in joints):
                    raise ValueError("Некорректный индекс кости")
                relevant.update(joints)
                skeleton = skin.get("skeleton")
                if skeleton is not None:
                    if type(skeleton) is not int or not 0 <= skeleton < len(nodes):
                        raise ValueError("Некорректный индекс корня скелета")
                    relevant.add(skeleton)
                skins.append((skeleton, joints, _inverse_bind(stream, doc, binary, skin, len(joints))))

            morphs = {}
            for index, node in enumerate(nodes):
                if "mesh" not in node:
                    continue
                mesh = meshes[node["mesh"]]
                counts = [len(part.get("targets", [])) for part in mesh["primitives"]]
                if any(counts):
                    relevant.add(index)
                    extras = mesh.get("extras")
                    names = extras.get("targetNames", []) if isinstance(extras, dict) else []
                    morphs[index] = (names, counts, node.get("weights", mesh.get("weights")))
                if "skin" in node:
                    relevant.add(index)

            for index in tuple(relevant):
                visited = {index}
                while (index := parents.get(index)) is not None:
                    if index in visited:
                        raise ValueError("Иерархия модели замкнулась в цикл")
                    visited.add(index)
                relevant.update(visited)
            if not relevant:
                # This is a valid display model, but cannot restore a frozen pose.
                return ""
            bindings = [(index, parents.get(index), nodes[index].get("name"), _local(nodes[index]),
                         nodes[index].get("skin"), morphs.get(index)) for index in sorted(relevant)]
            data = json.dumps([1, doc.get("scene", 0), skins, bindings], separators=(",", ":"), allow_nan=False)
            return sha256(data.encode("utf-8")).hexdigest()
    except GltfError:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Не удалось прочитать привязку GLB") from exc
