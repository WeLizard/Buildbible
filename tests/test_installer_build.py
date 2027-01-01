"""The Windows installer: what goes in, what it says and what it is allowed to delete. The built file itself is checked by
``tools/e2e/setup_check.py`` (install, run, update, remove)."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import sys
import zipfile
from pathlib import Path

import pytest

import buildbible
from buildbible.storage import db

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "installer/BuildBible.iss").read_text(encoding="utf-8-sig")
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
MODULES = {"pil": "pillow", "cv2": "opencv-python-headless", "skimage": "scikit-image", "py_vapid": "py-vapid", "http_ece": "http-ece"}
TRANSITIVE = {"starlette", "anyio", "urllib3", "certifi", "cryptography"}  # always come with fastapi, requests and py-vapid


@pytest.fixture(scope="module")
def builder():
    spec = importlib.util.spec_from_file_location("build_installer", ROOT / "tools/build_installer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def names(rows):
    return {re.match(r"[A-Za-z0-9_.-]+", row).group(0).lower().replace("_", "-") for row in rows}


def section(name):
    return re.search(rf"^\[{name}\]\n(.*?)(?=^\[)", SCRIPT.replace("\r\n", "\n"), re.M | re.S).group(1)


def test_the_version_is_written_once(builder):
    assert "version" in PROJECT["project"]["dynamic"] and "version" not in PROJECT["project"]
    assert builder.version() == buildbible.__version__ and re.fullmatch(r"\d+\.\d+\.\d+", buildbible.__version__)


def test_every_dependency_is_pinned_with_its_hash(builder):
    lock = builder.LOCK.read_text(encoding="utf-8")
    pinned = names(re.findall(r"^\S+==\S+", lock, re.M))
    extras = PROJECT["project"]["optional-dependencies"]
    wanted = names(row for row in PROJECT["project"]["dependencies"] if "python_version <" not in row) | names(extras["workbench"]) | names(extras["snip"])
    assert wanted <= pinned, "refresh it: python tools/build_installer.py --lock"
    assert all("--hash=sha256:" in part for part in re.split(r"^(?=\S+==)", lock, flags=re.M)[1:])


def test_the_server_imports_only_what_the_package_asks_for():
    """A package that is here only thanks to the tests is missing in a clean installation."""
    declared = names(PROJECT["project"]["dependencies"]) | names(PROJECT["project"]["optional-dependencies"]["workbench"]) | TRANSITIVE
    known = sys.stdlib_module_names | {"buildbible", "tomllib"}  # tomllib: under Python 3.10 the declared tomli stands for it
    strange = set()
    for part in ("server", "core", "storage", "services", "onboarding"):
        for file in (ROOT / "src/buildbible" / part).rglob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                found = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
                for module in (name.split(".")[0] for name in found if name):
                    if module not in known:
                        if MODULES.get(module.lower(), module.lower().replace("_", "-")) not in declared:
                            strange.add(f"{file.relative_to(ROOT).as_posix()}: {module}")
    assert not strange


def test_the_program_goes_in_and_the_kitchen_stays_out(builder):
    files = set(builder.content())
    assert {"catalog/programs.json", "src/buildbible/desktop.py", "tools/buildbible_entry.py", "LICENSE", "THIRD_PARTY_NOTICES.md", "docs/PROGRAMS.md"} <= files
    assert {f.split("/")[0] for f in files} == {"src", "catalog", "skills", "tools", "docs", "LICENSE", "COMMERCIAL-LICENSE.md", "THIRD_PARTY_NOTICES.md"}
    asked = set()  # files beside src that the code reads
    for file in (ROOT / "src/buildbible").rglob("*.py"):
        asked |= {"/".join(re.findall(r'"([^"]+)"', tail)) for tail in re.findall(r'parents\[[34]\]((?: / "[^"]+")+)', file.read_text(encoding="utf-8"))}
    assert asked and {name for name in asked if (ROOT / name).is_file()} <= files


def test_the_reader_of_video_and_sound_comes_along_and_is_the_pinned_one(builder, tmp_path, monkeypatch):
    def packed(url, file):
        asked.append(url)
        with zipfile.ZipFile(file, "w") as out:
            for name in (*builder.DECODER_FILES, "bin/ffplay.exe", "doc/all.html"):
                out.writestr(f"{builder.DECODER['name']}/{name}", name)
        made.append(hashlib.sha256(file.read_bytes()).hexdigest())

    asked, made = [], []
    with pytest.raises(SystemExit, match="expected"):
        builder.decoder(tmp_path / "strange", packed)
    assert not (tmp_path / "strange").exists(), "another file than the pinned one leaves nothing"
    builder.decoder(tmp_path / "ffmpeg", lambda url, file: packed(url, file) or monkeypatch.setitem(builder.DECODER, "sha256", made[-1]))
    assert {p.relative_to(tmp_path / "ffmpeg").as_posix() for p in (tmp_path / "ffmpeg").rglob("*") if p.is_file()} == set(builder.DECODER_FILES)
    assert asked[0].startswith("https://github.com/") and builder.DECODER["name"] in asked[0]
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "GPL-3.0" in notices and "ffmpeg-9.1.tar.xz" in notices and re.search(r"-(\d+\.\d+)-", builder.DECODER["name"])[1] == "9.1", "the source of the very version inside is named"


def test_only_its_own_files_are_ever_deleted():
    deleted = re.findall(r'Name: "([^"]+)"', section("InstallDelete") + section("UninstallDelete"))
    assert set(deleted) == {r"{app}\app", r"{app}\python", r"{userstartup}\{#Name}.lnk", "{app}"}
    assert 'Type: dirifempty; Name: "{app}"' in SCRIPT
    before, after = SCRIPT.split("MB_DEFBUTTON2, IDNO) = IDYES")
    assert "DelTree(" not in before and set(re.findall(r"DelTree\((\w+)", after)) == {"Data", "UsualData"}, "the data goes only after a yes, and no is the default"
    assert "Named := Named + #13#10 + UsualData" in before and "CustomMessage('RemoveData'), [Named])" in before, "each folder that goes is named in the question"


def test_a_data_folder_given_from_outside_leaves_the_usual_one_alone():
    """A check with its own folder once wrote itself down as the data folder of the person at the computer."""
    write = re.search(r"if \(CurStep = ssPostInstall\)(.*?) then", SCRIPT, re.S)[1]
    assert "GetEnv('BUILDBIBLE_STATE_DIR') = ''" in write
    removal = SCRIPT.split("CurUninstallStep = usPostUninstall", 1)[1]
    assert "Usual := GetEnv('BUILDBIBLE_STATE_DIR') = ''" in removal and "Moved := Usual and" in removal
    assert re.search(r"if Usual then\s+RemoveDir\(UsualData\)", removal) and re.search(r"if Moved and HasData\(UsualData\) then\s+DelTree\(UsualData", removal)


def test_nothing_is_installed_for_the_whole_computer():
    assert "PrivilegesRequired=lowest" in SCRIPT


def test_the_installer_and_the_program_look_for_the_data_in_the_same_place(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert db.user_data_dir() == tmp_path / "BuildBible" and r"ExpandConstant('{localappdata}\{#Name}')" in SCRIPT and '#define Name "BuildBible"' in SCRIPT
    assert db.POINTER in SCRIPT and "GetEnv('BUILDBIBLE_STATE_DIR')" in SCRIPT and "buildbible.db" in SCRIPT


def test_both_languages_say_the_same_things():
    said = {lang: set(re.findall(rf"^{lang}\.(\w+)=", section("CustomMessages"), re.M)) for lang in ("ru", "en")}
    assert said["ru"] == said["en"] and set(re.findall(r"CustomMessage\('(\w+)'\)", SCRIPT)) <= said["ru"]
    assert set(re.findall(r"\{cm:(\w+)\}", SCRIPT)) - {"CreateDesktopIcon"} <= said["ru"]
    for page in ("about", "look", "license"):
        heads = [(ROOT / f"installer/pages/{page}.{lang}.md").read_text(encoding="utf-8") for lang in ("ru", "en")]
        assert [re.match(r"#* |- |", line).group(0) for line in heads[0].splitlines()] == [re.match(r"#* |- |", line).group(0) for line in heads[1].splitlines()], page


def test_a_page_becomes_text_the_wizard_can_show(builder):
    made = builder.rtf("# Имя\n\n- путь app\\docs {все}\n", "GNU\nAGPL")
    assert made.isascii() and made.startswith(r"{\rtf1") and made.count("{") - made.count(r"\{") == made.count("}") - made.count(r"\}")
    assert r"\u1048?" in made and r"app\\docs \{" in made and r"GNU\line AGPL" in made


def test_one_ground_lies_under_every_page(builder, tmp_path):
    """The picture is part of the window: no page has a picture of its own beside a foreign grey, and its edge is not seen."""
    from PIL import Image
    builder.pages(tmp_path, sys.executable)
    for name in ("welcome", "page", "finish"):
        for size in builder.WINDOW:
            with Image.open(tmp_path / f"{name}-{size[0]}.png") as made:
                assert made.size == size
    ground = "17, 26, 33"
    assert re.search(r"^WizardImageFile=$", SCRIPT, re.M) and re.search(r"^WizardSmallImageFile=$", SCRIPT, re.M)
    assert "WizardBackColor=#{:02x}{:02x}{:02x}".format(*map(int, ground.split(", "))) in SCRIPT
    assert f"INK, LIGHT, LINE = ({ground})" in (ROOT / "installer/ground.py").read_text(encoding="utf-8")
    with Image.open(tmp_path / f"welcome-{builder.WINDOW[-1][0]}.png") as made:
        row = [sum(made.convert("RGB").getpixel((x, made.height // 5))) for x in range(made.width // 4, made.width // 2)]
    assert max(abs(a - b) for a, b in zip(row, row[4:])) < 60, "the picture ends with a step"


def test_the_formatted_pages_bring_their_own_colour(builder):
    """Taken out of the grey style of the wizard, a text is black on our dark ground unless it says otherwise."""
    page = builder.rtf("# A\n\n- b", "tail")
    assert page.index(r"\colortbl;\red232\green239\blue243;") < page.index(r"\cf1") < page.index("A\\b0")
