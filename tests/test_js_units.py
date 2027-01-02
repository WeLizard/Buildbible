"""The Studio's pure JS modules have node unit tests (tests/*.mjs); run them with the rest of the suite.

Without this hook nothing ran them: neither pytest nor CI knew they exist.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = sorted(Path(__file__).parent.glob("test_*.mjs"))


@pytest.mark.timeout(330)      # all of them go in one run: on a slow Windows machine longer than the usual two minutes
def test_node_unit_tests_pass():
    node = shutil.which("node")
    assert node, "Node.js is needed for the Studio's JS unit tests (tests/*.mjs)"
    assert TESTS, "no tests/*.mjs found"
    result = subprocess.run([node, "--test", *map(str, TESTS)], capture_output=True, text=True,
                            env={**os.environ, "BUILDBIBLE_PYTHON": sys.executable}, encoding="utf-8", errors="replace", timeout=300)
    assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]
