"""The built installer on a real Windows: install, run, update over a running program and by the program itself, remove.

    python tools/e2e/setup_check.py --setup artifacts/installer/BuildBible-Setup-0.2.0.exe --dir D:\\check --out artifacts/installer/proof

It installs into ``--dir`` with its own data folder and its own port, so a BuildBible that is already used on this computer is
not touched; only the entry of the Start menu appears for the time of the check. ``--remove-data`` also checks the removal of
the data. The program itself is examined by ``installed_check.py`` (a browser, agents, no network), started in between.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from buildbible.core import owner_token
from buildbible.server.reach import studio_is_running

HERE = Path(__file__).resolve().parent
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_for(what, seconds: float = 60) -> bool:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if what():
            return True
        time.sleep(0.5)
    return False


def registered() -> dict:
    """What Windows shows in its list of programs, for the current user."""
    import winreg
    try:
        programs = winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY)
    except FileNotFoundError:
        return {}  # a new user of Windows: nothing has been installed for them yet
    with programs as root:
        for index in range(winreg.QueryInfoKey(root)[0]):
            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                try:
                    if winreg.QueryValueEx(key, "DisplayName")[0] == "BuildBible":
                        return {name: winreg.QueryValueEx(key, name)[0] for name in ("DisplayVersion", "InstallLocation", "UninstallString")}
                except OSError:
                    continue
    return {}


def moves_its_data(command: list, person: Path, url: str, env: dict) -> dict:
    """The first page moves the data of the program: the Studio closes, copies, points to the copy and opens there.

    ``command`` runs ``buildbible.desktop`` on the port of ``url``; ``person`` stands for the local folder of a Windows user.
    """
    env = {k: v for k, v in env.items() if k not in ("BUILDBIBLE_STATE_DIR", "BUILDBIBLE_HOME")} | {"LOCALAPPDATA": str(person)}
    here, there = person / "BuildBible", person.parent / "Другой диск" / "Данные BuildBible"
    person.mkdir(parents=True, exist_ok=True)
    there.parent.mkdir(parents=True, exist_ok=True)

    def desktop(*words: str) -> int:
        return subprocess.run([*command, *words], env=env, timeout=200).returncode

    def ask(path: str, state: Path, body: dict | None = None) -> dict:
        request = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                         headers={"X-BuildBible-Owner-Token": owner_token.read(state) or "", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    def opened_there() -> bool:
        try:
            return Path(ask("/api/start", there)["data_folder"]["path"]) == there
        except (OSError, ValueError, KeyError):
            return False  # it is still copying, or the old Studio answers

    checks = {}
    try:
        checks["starts_in_the_usual_folder"] = desktop("--no-browser") == 0 and (here / "buildbible.db").is_file()
        kept = here / "kept" / "заметка.txt"
        kept.parent.mkdir()
        kept.write_text("на месте", encoding="utf-8")
        checks["agrees_to_move"] = ask("/api/start/data", here, {"folder": str(there)}) == {"moving": True}
        checks["opens_on_the_new_place"] = wait_for(opened_there, 90)
        checks["everything_came_along"] = (there / "kept/заметка.txt").read_text(encoding="utf-8") == "на месте" and owner_token.read(there) == owner_token.read(here)
        checks["the_old_copy_stays"] = (here / "buildbible.db").is_file()
        checks["closes"] = desktop("--stop") == 0
        checks["the_next_start_finds_it"] = desktop("--no-browser") == 0 and opened_there()
    except (OSError, ValueError) as exc:  # what is not true yet stays named in the report
        checks["ended_without_an_error"] = False
        print(f"moving the data: {exc!r}")
    finally:
        desktop("--stop")
    return checks


def updates_itself(setup: Path, program: Path, data: Path, url: str, desktop) -> dict:
    """The owner presses «Обновить»: the program checks the installer, is replaced by it and opens again. The installed one is made older for that,
    and the installer already lies where a download would put it: the check needs no release and no network."""
    def ask(body: dict | None = None) -> dict:
        request = urllib.request.Request(url + "/api/updates", data=None if body is None else json.dumps(body).encode(),
                                         headers={"X-BuildBible-Owner-Token": owner_token.read(data) or "", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    def became(version: str) -> bool:
        try:
            now = ask()
        except (OSError, ValueError):
            return False  # it is being replaced
        return now["version"] == version and not now["work"]["step"]

    checks, module = {}, program / "app/src/buildbible/__init__.py"
    desktop("--stop")
    whole = module.read_text(encoding="utf-8")
    version = re.search(r'__version__ = "([^"]+)"', whole)[1]
    module.write_text(whole.replace(f'"{version}"', '"0.0.1"'), encoding="utf-8")
    (data / "updates").mkdir(exist_ok=True)
    shutil.copy2(setup, data / "updates" / setup.name)
    repository = json.loads((program / "app/catalog/community.json").read_text(encoding="utf-8"))["repository"]
    (data / "updates.json").write_text(json.dumps({"auto": False, "latest": {"version": version, "page": f"{repository}/releases/tag/v{version}", "news": "### News", "setup": {
        "name": setup.name, "url": f"{repository}/releases/download/v{version}/{setup.name}", "size": setup.stat().st_size,
        "sha256": hashlib.sha256(setup.read_bytes()).hexdigest(), "sums": ""}}}), encoding="utf-8")
    try:
        checks["the_old_one_sees_the_new"] = desktop("--no-browser") == 0 and ask()["can"] and ask()["version"] == "0.0.1"
        checks["agrees"] = ask({"action": "install"})["work"]["step"] != ""
        checks["opens_again_as_the_new_one"] = wait_for(lambda: became(version), 300)
        now = ask()
        checks["says_what_it_was"] = (now["updated"] or {}).get("from") == "0.0.1" and not now["failed"] and not now["newer"]
        checks["the_installer_is_cleared_away"] = wait_for(lambda: bool(ask()) and not list((data / "updates").iterdir()), 30)
    except (OSError, ValueError, KeyError) as exc:
        checks["ended_without_an_error"] = False
        print(f"updating itself: {exc!r}")
    return checks


DECODER = """
import json, subprocess, sys
from pathlib import Path
from buildbible.extensions.workbench import media
made, decoder, prober = Path(sys.argv[1]) / "проба.mp4", media._decoder(), media._prober()
subprocess.run([*decoder, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10", "-f", "lavfi", "-i", "sine", "-t", "1", "-c:v", "libx264", str(made)], check=True)
said = subprocess.run([*prober, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(made)], check=True, capture_output=True, text=True).stdout
print(json.dumps([decoder[0], prober[0], float(said)]))
"""


def reads_video_and_sound(program: Path, out: Path, env: dict) -> bool:
    """A computer of a new person has no ffmpeg: the one of the installer makes a film and tells its length."""
    done = subprocess.run([str(program / "python/python.exe"), "-I", "-X", "utf8", "-c", DECODER, str(out)], env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        print(f"the decoder: {done.stderr[-800:]}")
        return False
    *tools, seconds = json.loads(done.stdout)
    return all(Path(tool).is_relative_to(program / "app/programs/ffmpeg") for tool in tools) and 0.9 < seconds < 1.2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--setup", type=Path, required=True)
    parser.add_argument("--dir", type=Path, required=True, help="an empty or missing folder for the check")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--remove-data", action="store_true")
    parser.add_argument("--no-browser-check", action="store_true", help="skip installed_check.py")
    args = parser.parse_args()
    root, out = args.dir.resolve(), args.out.resolve()
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"The folder is not empty: {root}")
    if registered():
        raise SystemExit(f"BuildBible is already installed here: {registered()['InstallLocation']}. The check would replace it.")
    out.mkdir(parents=True, exist_ok=True)
    program, data, agents = root / "program", root / "data", root / "home"
    agents.mkdir(parents=True)
    env = {**os.environ, "BUILDBIBLE_STATE_DIR": str(data), "BUILDBIBLE_AGENT_HOME": str(agents), "BUILDBIBLE_CLIENT_BIN_DIR": str(agents)}
    checks, times, port = {}, {}, free_port()
    note = Path(os.environ["LOCALAPPDATA"]) / "BuildBible/state_dir.txt"  # where the BuildBible of this person keeps its data
    noted = note.read_bytes() if note.is_file() else None
    url = f"http://127.0.0.1:{port}"
    pythonw = program / "python/pythonw.exe"

    def setup(name: str) -> int:
        started = time.monotonic()
        code = subprocess.run([str(args.setup.resolve()), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/LANG=ru", "/TASKS=", f"/DIR={program}",
                               f"/LOG={out / (name + '.log')}"], env=env).returncode
        times[name] = round(time.monotonic() - started, 1)
        return code

    def desktop(*words: str) -> int:
        return subprocess.run([str(pythonw), "-I", "-m", "buildbible.desktop", "--port", str(port), *words], env=env, timeout=200).returncode

    try:
        checks["installed"] = setup("install") == 0 and pythonw.is_file()
        checks["listed_in_windows"] = Path(registered().get("InstallLocation", "x")) == program
        checks["the_code_comes_from_the_program"] = Path(subprocess.check_output([str(program / "python/python.exe"), "-I", "-c", "import buildbible; print(buildbible.__file__)"],
                                                                                 text=True, encoding="utf-8").strip()) == program / "app/src/buildbible/__init__.py"
        checks["reads_video_and_sound"] = reads_video_and_sound(program, agents, env)
        started = time.monotonic()
        checks["starts_as_from_the_menu"] = desktop("--no-browser") == 0 and studio_is_running(url)
        times["first start"] = round(time.monotonic() - started, 1)
        checks["closes_by_name"] = desktop("--stop") == 0 and not studio_is_running(url)
        for name, passed in moves_its_data([str(pythonw), "-I", "-m", "buildbible.desktop", "--port", str(port)], root / "person", url, env).items():
            checks[f"data moves: {name}"] = passed
        if not args.no_browser_check:
            checks["works_in_a_browser_and_for_an_agent"] = subprocess.run([sys.executable, str(HERE / "installed_check.py"), "--root", str(program), "--out", str(out)]).returncode == 0
        # an update comes while the program runs and an agent holds its server
        desktop("--no-browser")
        held = subprocess.Popen([str(program / "python/python.exe"), "-I", "-c", "import time; print('up', flush=True); time.sleep(600)"], stdout=subprocess.PIPE)
        held.stdout.readline()
        stray = program / "app/src/buildbible/left_from_the_old_version.py"
        stray.write_text("", encoding="utf-8")
        marks = {p: p.read_bytes() for p in (data / "owner.token", data / "buildbible.db") if p.is_file()}
        checks["updates_over_a_running_program"] = setup("update") == 0 and held.poll() is not None and not studio_is_running(url)
        checks["nothing_of_the_old_version_is_left"] = not stray.exists() and pythonw.is_file()
        checks["data_survives_the_update"] = len(marks) == 2 and all(p.is_file() for p in marks) and (data / "owner.token").read_bytes() == marks[data / "owner.token"]
        checks["starts_after_the_update"] = desktop("--no-browser") == 0
        started = time.monotonic()
        for name, passed in updates_itself(args.setup.resolve(), program, data, url, desktop).items():
            checks[f"updates itself: {name}"] = passed
        times["update by itself"] = round(time.monotonic() - started, 1)
        log = data / "logs/update.log"
        if log.is_file():
            shutil.copy2(log, out / "update_by_itself.log")
        # the removal, also while it runs
        remover = program / "unins000.exe"
        started = time.monotonic()
        subprocess.run([str(remover), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", *(["/REMOVEDATA=yes"] if args.remove_data else [])], env=env)
        checks["removed_completely"] = wait_for(lambda: not program.exists()) and not registered() and not studio_is_running(url)
        times["removal"] = round(time.monotonic() - started, 1)
        checks["the_data_of_this_person_is_not_touched"] = (note.read_bytes() if note.is_file() else None) == noted
        checks["data_is_removed_on_request" if args.remove_data else "data_stays"] = wait_for(lambda: not data.exists(), 10) if args.remove_data else (data / "buildbible.db").is_file()
    finally:
        if pythonw.is_file():
            desktop("--stop", "--all")
        if program.exists():
            checks["left_behind"] = False
            print("still here:", *[str(p) for p in list(program.rglob("*"))[:20]], sep="\n  ")
        report = {"checks": checks, "seconds": times}
        (out / "setup.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = bool(checks) and all(checks.values())
    if ok:
        shutil.rmtree(root, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
