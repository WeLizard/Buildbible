"""Build the Windows installer: the program, its own Python and the packages in one file.

    python tools/build_installer.py                        artifacts/installer/BuildBible-Setup-<version>.exe
    python tools/build_installer.py --stage-only DIR       only the files, ready to run from DIR
    python tools/build_installer.py --python DIR           a standalone Python to put inside (by default uv's own)

Needs ``uv`` (the standalone Python and the packages of ``installer/requirements.lock``, checked by their hashes) and
Inno Setup 6.3 or newer. What goes in is taken from the list of git: a stray file of the folder does not get into the installer.
After a change of the dependencies in ``pyproject.toml`` refresh the pinned packages: ``--lock``.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Iterable, List

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer"
LOCK = INSTALLER / "requirements.lock"
PYTHON = "3.12"
# what a running program reads; tests, plans and the kitchen of the repository stay out
CONTENT = ("src/", "catalog/", "skills/", "tools/buildbible_entry.py", "LICENSE", "COMMERCIAL-LICENSE.md", "THIRD_PARTY_NOTICES.md", "docs/PROGRAMS.md")
UNUSED = ("include", "libs", "Scripts", "Lib/test", "Lib/idlelib", "Lib/lib2to3", "Lib/turtledemo", "Lib/ensurepip", "Lib/EXTERNALLY-MANAGED", "tcl/tk8.6/demos")
# the window of the wizard at the scales 100, 125, 150, 200 and 250 % (the manual of Inno Setup, WizardBackImageFile)
WINDOW = ((596, 432), (796, 576), (994, 720), (1272, 922), (1630, 1148))
# the reader of video and sound: the tools of speech, video, faces and sound start nothing without it, and a new person has none.
# A build with both programs (many tools ask ffprobe for the length) and libx264; its license is GPL-3.0 (THIRD_PARTY_NOTICES.md).
DECODER = {"name": "ffmpeg-9.1-essentials_build", "sha256": "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
           "url": "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"}
DECODER_FILES = ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "README.txt")
PATH_FILE = "..\\..\\..\\app\\src\n"  # beside the packages: the program is imported from its own folder


def version() -> str:
    text = (ROOT / "src/buildbible/__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.M).group(1)


def run(argv: List[str], **options) -> str:
    done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, encoding="utf-8", errors="replace", **options)
    if done.returncode:
        raise SystemExit(f"{argv[0]}: {done.stdout[-3000:]}{done.stderr[-3000:]}")
    return done.stdout


def lock() -> None:
    run(["uv", "pip", "compile", ROOT / "pyproject.toml", "--extra", "workbench", "--extra", "snip", "--python-version", PYTHON,
         "--python-platform", "windows", "--generate-hashes", "--no-header", "--no-annotate", "--upgrade", "-o", LOCK])


def content() -> List[str]:
    files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    return [f for f in files if f and any(f == c or (c.endswith("/") and f.startswith(c)) for c in CONTENT)]


def standalone_python(given: str = "") -> Path:
    """uv's build is relocatable and self-contained; the Python of python.org needs an installation."""
    home = Path(given) if given else Path(run(["uv", "python", "find", "--python-preference", "only-managed", PYTHON]).strip()).parent
    if not (home / "pythonw.exe").is_file() or (home / "pyvenv.cfg").exists():
        raise SystemExit(f"Not a standalone Python: {home}")
    return home


def packages_page(python: Path) -> str:
    """Names, versions and licenses of the packages inside, as their authors state them."""
    code = ("from importlib.metadata import distributions\n"
            "for d in sorted(distributions(), key=lambda d: d.metadata['Name'].lower()):\n"
            "    m = d.metadata\n"
            "    said = m.get('License-Expression') or '; '.join(c.split('::')[-1].strip() for c in m.get_all('Classifier') or [] if c.startswith('License ::')) or (m.get('License') or '').strip().splitlines()[:1]\n"
            "    said = said if isinstance(said, str) else ''.join(said)\n"
            "    print('|', m['Name'], '|', d.version, '|', said[:120] or 'см. папку пакета', '|')\n")
    rows = run([python, "-I", "-X", "utf8", "-c", code])
    return ("# Пакеты Python внутри установщика\n\nPython: лицензия PSF, текст в `python\\LICENSE.txt`. Тексты лицензий пакетов лежат в папках "
            "`python\\Lib\\site-packages\\*.dist-info`.\n\n| Пакет | Версия | Лицензия |\n| --- | --- | --- |\n" + rows)


def download(url: str, file: Path) -> None:
    with urllib.request.urlopen(url, timeout=120) as answer, file.open("wb") as out:
        shutil.copyfileobj(answer, out)


def decoder(target: Path, take: Callable[[str, Path], None] = download) -> None:
    """``programs/ffmpeg``: where ``onboarding/programs.py`` looks first. Another file than the pinned one stops the build."""
    with tempfile.TemporaryDirectory(prefix="bb-decoder-", ignore_cleanup_errors=True) as work:
        file = Path(work) / "decoder.zip"
        take(DECODER["url"], file)
        found = hashlib.sha256(file.read_bytes()).hexdigest()
        if found != DECODER["sha256"]:
            raise SystemExit(f"{DECODER['url']}: sha256 {found}, expected {DECODER['sha256']}")
        with zipfile.ZipFile(file) as packed:
            for name in DECODER_FILES:
                copy = target / name
                copy.parent.mkdir(parents=True, exist_ok=True)
                with packed.open(f"{DECODER['name']}/{name}") as source, copy.open("wb") as out:
                    shutil.copyfileobj(source, out)


def trim(packages: Path) -> None:
    """The tests that the big packages carry with them are never imported by the program."""
    for name in ("numpy", "scipy", "skimage", "networkx"):
        for folder in list((packages / name).rglob("tests")):
            if folder.is_dir():
                shutil.rmtree(folder)


def stage(target: Path, python: str = "") -> Path:
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"The folder is not empty: {target}")
    source = standalone_python(python)
    skipped = {os.path.normcase(str(source / part)) for part in UNUSED}
    shutil.copytree(source, target / "python", ignore=lambda folder, names: [n for n in names if n == "__pycache__" or n.endswith(".pdb")
                                                                              or os.path.normcase(str(Path(folder) / n)) in skipped])
    executable, packages = target / "python/python.exe", target / "python/Lib/site-packages"
    run(["uv", "pip", "install", "--python", executable, "--break-system-packages", "--require-hashes", "--link-mode", "copy", "-r", LOCK])
    shutil.rmtree(target / "python/Scripts", ignore_errors=True)  # launchers with the paths of this computer
    trim(packages)
    (packages / "buildbible.pth").write_text(PATH_FILE, encoding="utf-8")
    for name in content():
        copy = target / "app" / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, copy)
    decoder(target / "app/programs/ffmpeg")
    shutil.copy2(ROOT / "src/buildbible/web/favicon.ico", target / "BuildBible.ico")
    (target / "app/docs/PACKAGES.md").write_text(packages_page(executable), encoding="utf-8")
    run([executable, "-I", "-X", "utf8", "-c", "import buildbible.server.app, buildbible.cli, buildbible.snip.app, cv2, scipy.ndimage, skimage, tkinter"])
    # byte code beforehand: the program starts at full speed the first time, and its folder does not change later
    subprocess.run([str(executable), "-I", "-m", "compileall", "-q", "-j", "4", "-s", str(target), str(target / "python/Lib"), str(target / "app/src")],
                   stdout=subprocess.DEVNULL, check=False)  # a few samples of old syntax in packages do not compile, and nobody imports them
    return target


def rtf(markdown: str, tail: str = "") -> str:
    """Headings, bullets and paragraphs of a page as RTF: what the wizard can show. ``tail``: a plain text after it."""
    def plain(text: str) -> str:
        text = text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
        return "".join(c if ord(c) < 128 else rf"\u{ord(c) if ord(c) < 32768 else ord(c) - 65536}?" for c in text)

    out = [r"{\rtf1\ansi\deff0{\fonttbl{\f0\fswiss Segoe UI;}{\f1\fmodern Consolas;}}{\colortbl;\red232\green239\blue243;}\cf1\f0\fs19"]
    for line in markdown.splitlines():
        if line.startswith("# "):
            out.append(rf"\pard\sa120\b\fs28 {plain(line[2:])}\b0\fs19\par")
        elif line.startswith("## "):
            out.append(rf"\pard\sb160\sa60\b\fs21 {plain(line[3:])}\b0\fs19\par")
        elif line.startswith("- "):
            out.append(rf"\pard\li240\fi-240\tx240\sa50\u8226?\tab {plain(line[2:])}\par")
        elif line.strip():
            out.append(rf"\pard\sa100 {plain(line)}\par")
    if tail:
        out.append(r"\pard\sb200\f1\fs16 " + r"\line ".join(plain(line) for line in tail.splitlines()) + r"\par")
    return "\n".join([*out, "}"])


def pages(target: Path, python: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for source in (INSTALLER / "pages").glob("*.md"):
        tail = (ROOT / "LICENSE").read_text(encoding="utf-8") if source.name.startswith("license.") else ""
        (target / source.with_suffix(".rtf").name).write_text(rtf(source.read_text(encoding="utf-8"), tail), encoding="ascii")
    run([python, "-I", INSTALLER / "ground.py", INSTALLER / "pages", target, *[f"{w}x{h}" for w, h in WINDOW]])
    return target


def inno(given: str = "") -> str:
    homes = [os.environ.get(name, "") for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    places: Iterable[Path] = (Path(home) / part / f"Inno Setup {number}" / "ISCC.exe" for number in (7, 6) for home in homes if home for part in ("", "Programs"))
    found = given or shutil.which("ISCC") or next((str(p) for p in places if p.is_file()), "")
    if not found:
        raise SystemExit("Inno Setup is not found: https://jrsoftware.org/isdl.php")
    return found


def build(out: Path, python: str = "", compiler: str = "", fast: bool = False) -> Path:
    compiler = inno(compiler)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bb-installer-", ignore_cleanup_errors=True) as work:
        files = stage(Path(work) / "stage", python)
        run([compiler, "/Qp", f"/DStage={files}", f"/DPages={pages(Path(work) / 'pages', files / 'python/python.exe')}", f"/DWindowWidths={', '.join(str(w) for w, _ in WINDOW)}",
             f"/DAppVersion={version()}", f"/DOutput={out.resolve()}",
             *(["/DFast"] if fast else []), INSTALLER / "BuildBible.iss"])
    setup = out / f"BuildBible-Setup-{version()}.exe"
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    setup.with_name(setup.name + ".sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    print(f"{setup}\n{setup.stat().st_size / 1e6:.0f} MB, sha256 {digest}")
    return setup


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/installer")
    parser.add_argument("--python", default="", help="folder of a standalone Python")
    parser.add_argument("--iscc", default="", help="path to ISCC.exe")
    parser.add_argument("--stage-only", type=Path, metavar="DIR")
    parser.add_argument("--fast", action="store_true", help="light compression: for a check, not for a release")
    parser.add_argument("--lock", action="store_true", help="refresh installer/requirements.lock")
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("The installer is built on Windows.")
    if args.lock:
        lock()
    elif args.stage_only:
        print(stage(args.stage_only.resolve(), args.python))
    else:
        build(args.out, args.python, args.iscc, args.fast)
    return 0


if __name__ == "__main__":
    sys.exit(main())
