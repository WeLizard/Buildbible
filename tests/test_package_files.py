"""What an installed BuildBible takes with it: the screens, plans and packs lie beside the code and must be named in pyproject.toml, or the
program that was put by pip opens empty windows."""
from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.9, 3.10
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
WORDS = {".gitignore", "README.md", "ANIMATION_DEPS.md"}
SAMPLES = ("extensions/city_generator/",)      # pictures for the person who reads the code: no screen opens them


@lru_cache(maxsize=None)
def _pattern(glob):
    """A glob as setuptools reads it: «*» stays in its folder, «**/» goes through any number of them."""
    return re.compile("".join({"**/": "(?:[^/]+/)*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part)) for part in re.split(r"(\*\*/|\*|\?)", glob)))


def test_a_glob_through_folders_is_read_as_setuptools_reads_it():
    assert [bool(_pattern("samples/**/*").fullmatch(name)) for name in ("samples/a.md", "samples/one/deep/b.png", "sample/a.md")] == [True, True, False]
    assert [bool(_pattern("ui/*.js").fullmatch(name)) for name in ("ui/a.js", "ui/deep/a.js", "ui/a.jsx")] == [True, False, False]


def test_every_file_the_program_opens_goes_into_the_package():
    named = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]
    if (ROOT / ".git").exists():
        listed = subprocess.run(["git", "ls-files", "-coz", "--exclude-standard", "src/buildbible"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")[:-1]  # -z: git quotes Russian names without it
    else:       # a copy taken out of git has nothing but the files of the project
        listed = [p.relative_to(ROOT).as_posix() for p in (ROOT / "src/buildbible").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert len(listed) > 100
    lost = []
    for name in listed:
        rel = PurePosixPath(name).relative_to("src/buildbible")
        if rel.suffix == ".py" or rel.name in WORDS or str(rel).startswith(SAMPLES) or not (ROOT / name).is_file():
            continue
        homes = rel.parents       # setuptools takes every folder for a package, with __init__.py or without
        inside = [(rel.relative_to(home), glob) for home in homes for glob in (*named.get(".".join(("buildbible", *home.parts)), ()), *named["*"])]
        if not any(_pattern(glob).fullmatch(str(path)) for path, glob in inside):
            lost.append(str(rel))
    assert lost == []
