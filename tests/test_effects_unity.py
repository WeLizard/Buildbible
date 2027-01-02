"""The player of effects for Unity is a package that lives with the workbench. Without Unity two things are held here: the made files are as the
Studio is now, and its counting of particles gives the same numbers as the code that draws in the Studio."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def run(*args):
    done = subprocess.run([*map(str, args)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
    return done.stdout


def test_made_files_of_the_package_are_as_the_studio_is_now():
    run(shutil.which("node"), "tools/effects_unity.mjs", "--check")


def test_particles_are_counted_as_in_the_studio(tmp_path):
    assert shutil.which("dotnet"), "The .NET SDK is needed: the player for Unity is checked without Unity (tests/effects_unity)"
    assert '"cases":' in run(shutil.which("node"), "tests/effects_unity/numbers.mjs", tmp_path)
