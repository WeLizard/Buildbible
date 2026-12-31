"""Entry point for agent clients: runs the BuildBible CLI from this checkout.

Claude Code and Codex start MCP servers and hooks with their own environment, where
the PYTHONPATH of the Studio does not exist. This script finds the
package next to itself, so the settings written by "Подключить агента" work whether
or not BuildBible is installed as a package.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from buildbible.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
