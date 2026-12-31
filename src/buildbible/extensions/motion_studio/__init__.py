"""Shared Motion Studio helpers: character rigging, motion generation, checks and pack export.

Heavy numerical dependencies (``numpy``, ``scipy``, ``PIL``) are intentionally kept out of
package top-level imports so BuildBible Studio loads cleanly in lean environments and delegates
array/mesh work to ``worker.py`` in the configured Python runtime.
"""
from __future__ import annotations

__all__ = ["presets", "providers"]
