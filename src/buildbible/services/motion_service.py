"""Motion Blending and DAG Validation Service (BB-24).
Provides temporal interpolation for animation clip transitions and
rigorous cycle detection for execution/blend graphs.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Set, Tuple


class MotionService:
    @staticmethod
    def evaluate_motion_transition(
        source_clip: str,
        target_clip: str,
        duration_sec: float,
        elapsed_sec: float,
        curve: str = "smoothstep"
    ) -> Dict[str, Any]:
        """Calculates factual temporal blending weights across transition duration (BB-24)."""
        duration = max(0.001, float(duration_sec))
        elapsed = max(0.0, float(elapsed_sec))
        alpha = min(1.0, elapsed / duration)

        if curve == "smoothstep":
            # 3*x^2 - 2*x^3
            blend_factor = alpha * alpha * (3.0 - 2.0 * alpha)
        elif curve == "ease_in":
            blend_factor = alpha * alpha
        elif curve == "ease_out":
            blend_factor = 1.0 - (1.0 - alpha) * (1.0 - alpha)
        else:  # linear
            blend_factor = alpha

        weight_target = round(float(blend_factor), 4)
        weight_source = round(float(1.0 - blend_factor), 4)

        return {
            "source_clip": source_clip,
            "target_clip": target_clip,
            "duration_sec": duration,
            "elapsed_sec": elapsed,
            "progress": round(alpha, 4),
            "is_complete": elapsed >= duration,
            "weights": {
                source_clip: weight_source,
                target_clip: weight_target,
            }
        }

    @staticmethod
    def validate_graph_cycles(
        node_ids: List[str], edges: List[Tuple[str, str]]
    ) -> Dict[str, Any]:
        """Detects directed cycles in arbitrary graphs using 3-color DFS (BB-24)."""
        adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
        for src, dst in edges:
            if src in adj and dst in adj:
                adj[src].append(dst)

        color: Dict[str, int] = {nid: 0 for nid in node_ids}  # 0: unvisited, 1: visiting, 2: visited
        cycles: List[List[str]] = []
        path: List[str] = []

        def dfs(node: str):
            color[node] = 1
            path.append(node)
            for neighbor in adj[node]:
                if color[neighbor] == 1:
                    # Found cycle
                    cycle_start_idx = path.index(neighbor)
                    cycles.append(path[cycle_start_idx:] + [neighbor])
                elif color[neighbor] == 0:
                    dfs(neighbor)
            path.pop()
            color[node] = 2

        for nid in node_ids:
            if color[nid] == 0:
                dfs(nid)

        has_cycles = len(cycles) > 0
        return {
            "is_valid": not has_cycles,
            "has_cycles": has_cycles,
            "cycles": cycles,
            "total_nodes": len(node_ids),
            "total_edges": len(edges)
        }

    @classmethod
    def validate_motion_graph(
        cls, nodes: List[Dict[str, Any]], wires: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Validates motion graph node connections and ensures cycle-free topology (BB-24)."""
        node_ids = [n["id"] for n in nodes if "id" in n]
        edges = [(w["fromNode"], w["toNode"]) for w in wires if "fromNode" in w and "toNode" in w]
        return cls.validate_graph_cycles(node_ids, edges)
