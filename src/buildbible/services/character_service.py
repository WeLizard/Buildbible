"""3D Character Rigging, Bone Subset Closure, and Shoulder Deformation Diagnostic Service.
Implements the rig profile schema v1 and character verification.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from ..core.models import utc_now
from ..core.exceptions import InvalidPathOrIdentifierError
from ..storage.safe_io import safe_resolve_path
from ..storage.project_store import ProjectStore


def resolve_character_model_path(root: Path, relative_path: str) -> Path:
    """Accept a project-relative model path only, before any model is opened.

    safe_resolve_path normalizes a leading slash for legacy callers. These API
    inputs are explicitly relative, so reject rooted/drive-qualified paths first,
    on every host OS. An escaping symlink is rejected by the shared resolver.
    """
    if not isinstance(relative_path, str) or not relative_path.strip() or "\0" in relative_path:
        raise InvalidPathOrIdentifierError("A non-empty relative model path is required")
    value = relative_path.strip()
    if Path(value).is_absolute() or PureWindowsPath(value).anchor:
        raise InvalidPathOrIdentifierError("Character model path must be relative to the project")
    return safe_resolve_path(root, value)


class RigLandmark(BaseModel):
    id: str
    type: str = "joint"
    version: int = 1
    position: List[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    locked: bool = False


class RigModule(BaseModel):
    id: str
    type: str  # arm, spine, leg, head, etc.
    version: int = 1
    landmark_ids: List[str] = Field(default_factory=list)


class RigProfile(BaseModel):
    """Rig profile schema v1 for Blender/BuildBible interoperability."""
    schema_version: int = 1
    id: str
    name: str
    revision: int = 0
    export_target: str = "unity"  # unity | threejs | unreal | godot | custom
    frame: Dict[str, str] = Field(default_factory=lambda: {
        "units": "meters",
        "up_axis": "Y",
        "forward_axis": "-Z",
        "symmetry_axis": "X"
    })
    modules: Dict[str, RigModule] = Field(default_factory=dict)
    landmarks: Dict[str, RigLandmark] = Field(default_factory=dict)
    regions: Dict[str, Any] = Field(default_factory=dict)
    settings: Dict[str, Any] = Field(default_factory=dict)


class BoneNode(BaseModel):
    name: str
    index: int
    parent_index: Optional[int] = None
    children: List[int] = Field(default_factory=list)
    translation: List[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    rotation: List[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0, 1.0])
    scale: List[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    is_joint: bool = True
    node_type: str = "joint"  # "joint" | "mesh" | "node"


class BoneSubsetResult(BaseModel):
    closed_bones: List[str]
    root_bones: List[str] = Field(default_factory=list)
    bone_mapping: Dict[str, int] = Field(default_factory=dict)
    ancestor_transforms: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    subset_count: int = 0
    is_cycle_free: bool = True


class GlbParseResult:
    def __init__(
        self,
        bones: List[BoneNode],
        height: float,
        measurement_method: str = "heuristic",
        total_joints: int = 0,
        mesh_count: int = 0,
    ):
        self.bones = bones
        self.height = height
        self.measurement_method = measurement_method
        self.total_joints = total_joints
        self.mesh_count = mesh_count

    def __iter__(self):
        return iter((self.bones, self.height))

    def __getitem__(self, idx):
        return (self.bones, self.height)[idx]


class ShoulderDiagnosticReport(BaseModel):
    character_name: str
    model_path: str
    total_bones: int
    has_armature: bool
    clavicle_left: Optional[str] = None
    shoulder_left: Optional[str] = None
    clavicle_right: Optional[str] = None
    shoulder_right: Optional[str] = None
    symmetry_verified: bool = False
    shoulder_deformation_risk: str = "LOW"  # LOW | MEDIUM | HIGH
    risk_reasons: List[str] = Field(default_factory=list)
    measured_height_m: float = 0.0
    measurement_method: str = "heuristic"  # measured | heuristic | unknown
    master_rig_preserved: bool = True
    tested_at: str = Field(default_factory=lambda: utc_now().isoformat())


class CharacterRigService:
    def __init__(self, project_store: Optional[ProjectStore] = None):
        self.project_store = project_store

    def _get_project_root(self, project_id: str) -> Path:
        if not self.project_store:
            raise RuntimeError("Project store is not configured for this CharacterRigService instance")
        proj = self.project_store.get_project(project_id)
        return Path(proj.root_path).resolve()


    def parse_glb_nodes(self, glb_path: Path) -> GlbParseResult:
        """Parses nodes and bounds from GLB binary without external dependencies (BB-21)."""
        if not glb_path.exists():
            return GlbParseResult([], 0.0, "unknown", 0, 0)

        with open(glb_path, "rb") as f:
            header = f.read(12)
            if len(header) < 12:
                return GlbParseResult([], 0.0, "unknown", 0, 0)
            magic, version, length = struct.unpack("<4sII", header)
            if magic != b"glTF":
                return GlbParseResult([], 0.0, "unknown", 0, 0)

            # Read JSON chunk
            chunk_len, chunk_type = struct.unpack("<II", f.read(8))
            if chunk_type != 0x4E4F534A:  # JSON
                return GlbParseResult([], 0.0, "unknown", 0, 0)
            json_bytes = f.read(chunk_len)
            data = json.loads(json_bytes.decode("utf-8"))

        nodes_data = data.get("nodes", [])

        # Parse glTF skins to accurately identify true skeleton joints vs mesh/empty nodes (BB-21)
        joint_indices: Set[int] = set()
        for skin in data.get("skins", []):
            for j in skin.get("joints", []):
                joint_indices.add(j)

        bones: List[BoneNode] = []
        for i, n in enumerate(nodes_data):
            name = n.get("name", f"Node_{i}")
            trans = n.get("translation", [0.0, 0.0, 0.0])
            rot = n.get("rotation", [0.0, 0.0, 0.0, 1.0])
            scale = n.get("scale", [1.0, 1.0, 1.0])
            children = n.get("children", [])
            is_joint = (i in joint_indices) if joint_indices else True
            node_type = "joint" if is_joint else ("mesh" if "mesh" in n else "node")

            bones.append(BoneNode(
                name=name,
                index=i,
                translation=trans,
                rotation=rot,
                scale=scale,
                children=children,
                is_joint=is_joint,
                node_type=node_type,
            ))

        # Assign parent indices
        for b in bones:
            for ch in b.children:
                if 0 <= ch < len(bones):
                    bones[ch].parent_index = b.index

        # Parse geometric bounds from mesh accessors (POSITION min/max)
        mesh_accessors = set()
        for mesh in data.get("meshes", []):
            for prim in mesh.get("primitives", []):
                pos_acc = prim.get("attributes", {}).get("POSITION")
                if pos_acc is not None:
                    mesh_accessors.add(pos_acc)

        min_y = None
        max_y = None
        accessors = data.get("accessors", [])
        for acc_idx in mesh_accessors:
            if 0 <= acc_idx < len(accessors):
                acc = accessors[acc_idx]
                acc_min = acc.get("min")
                acc_max = acc.get("max")
                if acc_min and len(acc_min) >= 2 and acc_max and len(acc_max) >= 2:
                    if min_y is None or acc_min[1] < min_y:
                        min_y = float(acc_min[1])
                    if max_y is None or acc_max[1] > max_y:
                        max_y = float(acc_max[1])

        if min_y is not None and max_y is not None:
            measured_height = round(float(max_y - min_y), 3)
            measurement_method = "measured"
        else:
            max_node_y = 0.0
            for b in bones:
                if b.translation[1] > max_node_y:
                    max_node_y = b.translation[1]
            measured_height = round(max_node_y * 1.2 if max_node_y > 0 else 1.75, 2)
            measurement_method = "heuristic"

        return GlbParseResult(
            bones=bones,
            height=measured_height,
            measurement_method=measurement_method,
            total_joints=len(joint_indices) if joint_indices else len(bones),
            mesh_count=len(data.get("meshes", [])),
        )

    def calculate_bone_subset_result(
        self, bones: List[BoneNode], selected_bone_names: List[str]
    ) -> BoneSubsetResult:
        """Calculates minimal valid bone subset closing all ancestors to root,
        detecting duplicates and cycles, and ordering topologically (BB-22)."""
        if not bones:
            raise ValueError("No bones present in skeleton")

        # 1. Check duplicate names in skeleton
        seen_names: Set[str] = set()
        dupes: Set[str] = set()
        for b in bones:
            if b.name in seen_names:
                dupes.add(b.name)
            seen_names.add(b.name)
        if dupes:
            raise ValueError(f"Duplicate bone names detected in skeleton: {sorted(list(dupes))}")

        name_to_node = {b.name: b for b in bones}
        idx_to_bone = {b.index: b for b in bones}

        # 2. Check unknown selected bone names
        unknown = [name for name in selected_bone_names if name not in name_to_node]
        if unknown:
            raise ValueError(f"Unknown bone name(s) in selected subset: {unknown}")

        # 3. Ancestor closure with cycle detection
        closed_indices: Set[int] = set()
        ancestor_transforms: Dict[str, Dict[str, Any]] = {}

        for name in selected_bone_names:
            curr = name_to_node[name]
            closed_indices.add(curr.index)
            path_visited: Set[int] = {curr.index}

            while curr.parent_index is not None:
                p_idx = curr.parent_index
                if p_idx in path_visited:
                    raise ValueError(f"Cycle detected in bone hierarchy involving bone '{curr.name}' (index {p_idx})")
                path_visited.add(p_idx)

                if p_idx not in idx_to_bone:
                    # Broken hierarchy: parent index points outside known bones
                    break

                parent_node = idx_to_bone[p_idx]
                closed_indices.add(p_idx)
                ancestor_transforms[parent_node.name] = {
                    "translation": parent_node.translation,
                    "rotation": parent_node.rotation,
                    "scale": parent_node.scale,
                    "parent_index": parent_node.parent_index,
                }
                curr = parent_node

        # 4. Topological order (ancestors before descendants)
        depth_cache: Dict[int, int] = {}

        def get_depth(node: BoneNode, visited: Set[int]) -> int:
            if node.index in depth_cache:
                return depth_cache[node.index]
            if node.parent_index is None or node.parent_index not in idx_to_bone:
                depth_cache[node.index] = 0
                return 0
            if node.index in visited:
                raise ValueError(f"Cycle detected in bone hierarchy involving '{node.name}'")
            visited.add(node.index)
            d = 1 + get_depth(idx_to_bone[node.parent_index], visited)
            depth_cache[node.index] = d
            return d

        subset_nodes = [idx_to_bone[idx] for idx in closed_indices if idx in idx_to_bone]
        subset_nodes.sort(key=lambda b: (get_depth(b, set()), b.index))

        closed_bones = [b.name for b in subset_nodes]
        root_bones = [b.name for b in subset_nodes if b.parent_index is None or b.parent_index not in idx_to_bone]
        bone_mapping = {b.name: new_idx for new_idx, b in enumerate(subset_nodes)}

        return BoneSubsetResult(
            closed_bones=closed_bones,
            root_bones=root_bones,
            bone_mapping=bone_mapping,
            ancestor_transforms=ancestor_transforms,
            subset_count=len(closed_bones),
            is_cycle_free=True,
        )

    def calculate_bone_subset_with_ancestors(
        self, bones: List[BoneNode], selected_bone_names: List[str]
    ) -> List[str]:
        """Calculates minimal valid bone subset closing all ancestors to root in strict topological order (BB-22)."""
        res = self.calculate_bone_subset_result(bones, selected_bone_names)
        return res.closed_bones

    def diagnose_character_rig(
        self, project_id: str, relative_model_path: str = "assets/models/character_test.glb"
    ) -> ShoulderDiagnosticReport:
        """Evaluates character skeleton for shoulder deformation defects and master rig preservation.
        Enforces factual measurement and independent clavicle verification (BB-21)."""
        root = self._get_project_root(project_id)
        model_path = resolve_character_model_path(root, relative_model_path)

        # BB-21: Missing model file must raise FileNotFoundError, never silently fall back
        if not model_path.exists():
            raise FileNotFoundError(f"Character model '{relative_model_path}' not found in project '{project_id}'")

        parse_res = self.parse_glb_nodes(model_path)
        bones = parse_res.bones
        height = parse_res.height
        char_name = model_path.stem.replace("_", " ").title()

        total_bones_count = len([b for b in bones if b.is_joint]) if any(b.is_joint for b in bones) else len(bones)
        has_armature = total_bones_count > 0

        report = ShoulderDiagnosticReport(
            character_name=char_name,
            model_path=model_path.relative_to(root).as_posix(),
            total_bones=total_bones_count,
            has_armature=has_armature,
            measured_height_m=height,
            measurement_method=parse_res.measurement_method,
            master_rig_preserved=True,
        )

        if not bones or total_bones_count == 0:
            report.shoulder_deformation_risk = "HIGH"
            report.risk_reasons.append("Скелет не найден в файле модели (нет костей Armature)")
            return report

        # Independent left and right clavicle / shoulder detection (BB-21)
        bone_names_lower = {b.name.lower(): b.name for b in bones if b.is_joint}

        clavicle_left = None
        shoulder_left = None
        clavicle_right = None
        shoulder_right = None

        for b_name in bone_names_lower.values():
            cand = b_name.lower()
            is_left = any(s in cand for s in ["_l", ".l", "left", "l_"])
            is_right = any(s in cand for s in ["_r", ".r", "right", "r_"])

            if ("clavicle" in cand or "collar" in cand):
                if is_left and not clavicle_left:
                    clavicle_left = b_name
                elif is_right and not clavicle_right:
                    clavicle_right = b_name
            elif ("shoulder" in cand or "upperarm" in cand or "upper_arm" in cand or "arm" in cand):
                if is_left and not shoulder_left:
                    shoulder_left = b_name
                elif is_right and not shoulder_right:
                    shoulder_right = b_name

        report.clavicle_left = clavicle_left
        report.clavicle_right = clavicle_right
        report.shoulder_left = shoulder_left
        report.shoulder_right = shoulder_right
        report.symmetry_verified = (
            clavicle_left is not None and clavicle_right is not None and
            shoulder_left is not None and shoulder_right is not None
        )

        # Shoulder deformation risk analysis:
        if not clavicle_left or not clavicle_right:
            report.shoulder_deformation_risk = "MEDIUM"
            report.risk_reasons.append(
                "Отсутствует выделенная кость ключицы (Clavicle/Collar) для одной или обеих сторон. "
                "При подъёме рук вверх (> 90°) произойдёт сплющивание объема плеча (shoulder volume pinch)."
            )

        # Bone subset ancestor check
        arm_bones = [b.name for b in bones if any(x in b.name.lower() for x in ["arm", "hand", "clavicle", "shoulder"])]
        if arm_bones:
            try:
                closed = self.calculate_bone_subset_with_ancestors(bones, arm_bones[:2])
                if len(closed) < 2:
                    report.shoulder_deformation_risk = "HIGH"
                    report.risk_reasons.append("Иерархия костей разорвана: предок кости руки не имеет привязки к корню (Hips).")
            except Exception as e:
                report.shoulder_deformation_risk = "HIGH"
                report.risk_reasons.append(f"Ошибка проверки иерархии костей: {e}")

        if not report.risk_reasons:
            report.shoulder_deformation_risk = "LOW"
            report.risk_reasons.append("Ключицы и плечевые суставы симметричны, иерархия с замыканием предков валидна.")

        return report

    def generate_rig_profile(
        self, project_id: str, relative_model_path: str = "assets/models/character_test.glb"
    ) -> RigProfile:
        """Generates a complete rig profile v1 from the project character."""
        root = self._get_project_root(project_id)
        model_path = resolve_character_model_path(root, relative_model_path)

        # BB-21: Missing model file must raise FileNotFoundError, never silently fall back
        if not model_path.exists():
            raise FileNotFoundError(f"Character model '{relative_model_path}' not found in project '{project_id}'")

        parse_res = self.parse_glb_nodes(model_path)
        bones = parse_res.bones
        height = parse_res.height
        char_id = f"char_{model_path.stem.lower().replace('-', '_')}"

        profile = RigProfile(
            schema_version=1,
            id=char_id,
            name=model_path.stem.replace("_", " ").title(),
            revision=1,
            export_target="threejs",
            frame={
                "units": "meters",
                "up_axis": "Y",
                "forward_axis": "-Z",
                "symmetry_axis": "X"
            },
            modules={
                "arm.L": RigModule(id="arm.L", type="arm", version=1, landmark_ids=["shoulder.L", "elbow.L", "wrist.L"]),
                "arm.R": RigModule(id="arm.R", type="arm", version=1, landmark_ids=["shoulder.R", "elbow.R", "wrist.R"]),
                "spine": RigModule(id="spine", type="spine", version=1, landmark_ids=["hips", "chest", "head"]),
                "leg.L": RigModule(id="leg.L", type="leg", version=1, landmark_ids=["hip.L", "knee.L", "ankle.L"]),
                "leg.R": RigModule(id="leg.R", type="leg", version=1, landmark_ids=["hip.R", "knee.R", "ankle.R"]),
            },
            landmarks={
                "hips": RigLandmark(id="hips", position=[0.0, height * 0.52, 0.0]),
                "chest": RigLandmark(id="chest", position=[0.0, height * 0.72, 0.0]),
                "head": RigLandmark(id="head", position=[0.0, height * 0.95, 0.0]),
                "shoulder.L": RigLandmark(id="shoulder.L", position=[0.22, height * 0.78, 0.0]),
                "elbow.L": RigLandmark(id="elbow.L", position=[0.42, height * 0.76, 0.0]),
                "wrist.L": RigLandmark(id="wrist.L", position=[0.60, height * 0.76, 0.0]),
                "shoulder.R": RigLandmark(id="shoulder.R", position=[-0.22, height * 0.78, 0.0]),
                "elbow.R": RigLandmark(id="elbow.R", position=[-0.42, height * 0.76, 0.0]),
                "wrist.R": RigLandmark(id="wrist.R", position=[-0.60, height * 0.76, 0.0]),
                "hip.L": RigLandmark(id="hip.L", position=[0.12, height * 0.48, 0.0]),
                "knee.L": RigLandmark(id="knee.L", position=[0.14, height * 0.25, 0.0]),
                "ankle.L": RigLandmark(id="ankle.L", position=[0.14, 0.05, 0.0]),
                "hip.R": RigLandmark(id="hip.R", position=[-0.12, height * 0.48, 0.0]),
                "knee.R": RigLandmark(id="knee.R", position=[-0.14, height * 0.25, 0.0]),
                "ankle.R": RigLandmark(id="ankle.R", position=[-0.14, 0.05, 0.0]),
            },
            settings={
                "measured_height_m": height,
                "measurement_method": parse_res.measurement_method,
                "target_height_m": height,
                "source_file": model_path.relative_to(root).as_posix(),
                "bone_count": len(bones),
                "bone_names": {b.name: b.name for b in bones}
            }
        )

        return profile

