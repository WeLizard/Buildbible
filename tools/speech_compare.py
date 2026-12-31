"""Compare the engines of «Речь в текст» on one recording with a known text: errors, time and memory of each.

    python tools/speech_compare.py --audio REC.wav --reference REC.txt [--state DIR] [--engine speech-sherpa ...] [--out FILE.json]

Each engine is run as the job runs it: the recording is turned into plain sound by ffmpeg, then
``media_workbench/speech_worker.py`` is started in the engine's own Python with the owner's settings (read from the
state folder, ``runtimes.speech`` and ``runtimes.speech-tiny``). Errors are counted against the reference after both
texts are made plain (small letters, ё → е, no punctuation): WER — wrong words, CER — wrong letters, both in per cent.
Prints a table and writes the numbers as JSON; the recording and the text never leave this computer.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
WORKER = ROOT / "src" / "buildbible" / "extensions" / "media_workbench" / "speech_worker.py"
RATE = 16000


def plain(text: str) -> List[str]:
    return re.sub(r"[^\w\s]+", " ", text.lower().replace("ё", "е")).split()


def distance(a: Sequence[Any], b: Sequence[Any]) -> int:
    """The least number of changes, insertions and removals that make ``a`` into ``b``."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def errors(reference: str, heard: str) -> Dict[str, float]:
    ref, got = plain(reference), plain(heard)
    letters_ref, letters_got = " ".join(ref), " ".join(got)
    return {"wer": round(100 * distance(ref, got) / max(1, len(ref)), 2),
            "cer": round(100 * distance(letters_ref, letters_got) / max(1, len(letters_ref)), 2),
            "words": len(ref), "heard_words": len(got)}


def _peak(pid: int, stop: threading.Event, seen: Dict[str, float]) -> None:
    try:
        import psutil  # type: ignore
    except ImportError:
        return
    try:
        process = psutil.Process(pid)
        while not stop.is_set():
            info = process.memory_info()
            seen["peak_mb"] = max(seen.get("peak_mb", 0.0), getattr(info, "peak_wset", info.rss) / 2**20)
            stop.wait(0.2)
    except psutil.Error:
        pass


def run(python: str, arguments: List[str], sound: Path, out: Path) -> Dict[str, Any]:
    began = time.perf_counter()
    child = subprocess.Popen([python, "-I", "-X", "utf8", str(WORKER), "--audio", str(sound), "--out", str(out), *arguments],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    stop, seen = threading.Event(), {}
    watch = threading.Thread(target=_peak, args=(child.pid, stop, seen), daemon=True)
    watch.start()
    output, _ = child.communicate()
    stop.set()
    watch.join()
    seconds = time.perf_counter() - began
    if child.returncode != 0:
        said = [line[7:] for line in output.splitlines() if line.startswith("ERROR: ")]
        raise RuntimeError(said[-1] if said else output[-500:])
    report = json.loads((out / "transcript.json").read_text(encoding="utf-8"))
    peak = report.get("peak_mb") or (round(seen["peak_mb"]) if "peak_mb" in seen else None)   # the program's own count first
    return {"seconds": round(seconds, 2), "recognize_seconds": report.get("seconds"), "peak_mb": peak,
            "text": report["text"], "words": len(report["words"]), "model": report.get("model")}


def engines_of(state: Optional[Path], language: str) -> Dict[str, Dict[str, Any]]:
    """The command of each engine with the owner's settings, the same as the executors of workbench/speech.py build."""
    from buildbible.onboarding import services
    from buildbible.extensions.workbench import speech

    found: Dict[str, Dict[str, Any]] = {}
    runtimes = services.runtimes(state) if state else {}
    try:
        runtime = speech.sherpa_runtime(runtimes.get("speech") or {})
        found["speech-sherpa"] = {"python": runtime["python"], "arguments": [
            "--model", runtime["model"], "--features", str(runtime["features"]), "--threads", str(runtime["threads"]), "--title", runtime["title"]]}
    except ValueError as exc:
        found["speech-sherpa"] = {"problem": str(exc)}
    tiny = runtimes.get("speech-tiny") or {}
    try:
        folder = speech.tiny_folder(tiny, state)
        found["speech-tinyasr"] = {"python": speech._tiny_python(tiny), "arguments": [
            "--engine", "tinyasr", "--model", str(folder), "--lang", language, "--title", "TinyASR"]}
    except ValueError as exc:
        found["speech-tinyasr"] = {"problem": str(exc)}
    return found


def main(argv=None) -> int:
    ask = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ask.add_argument("--audio", required=True, type=Path)
    ask.add_argument("--reference", required=True, type=Path, help="the text that is said in the recording, UTF-8")
    ask.add_argument("--state", type=Path, help="BuildBible's state folder: the owner's settings of the engines")
    ask.add_argument("--engine", action="append", help="only these (by default both)")
    ask.add_argument("--language", default="ru")
    ask.add_argument("--out", type=Path)
    args = ask.parse_args(argv)
    decoder = shutil.which("ffmpeg")
    if not decoder:
        print("нет ffmpeg", file=sys.stderr)
        return 2
    reference = args.reference.read_text(encoding="utf-8-sig")
    results: Dict[str, Any] = {"audio": args.audio.name, "language": args.language}
    with tempfile.TemporaryDirectory(prefix="speech-compare-") as work:
        sound = Path(work) / "sound.s16le"
        subprocess.run([decoder, "-v", "error", "-nostdin", "-y", "-i", str(args.audio), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", str(sound)], check=True)
        results["duration"] = round(sound.stat().st_size / 2 / RATE, 2)
        for name, engine in engines_of(args.state, args.language).items():
            if args.engine and name not in args.engine:
                continue
            if "problem" in engine:
                results[name] = {"problem": engine["problem"]}
                continue
            try:
                got = run(engine["python"], engine["arguments"], sound, Path(work) / name)
            except RuntimeError as exc:
                results[name] = {"problem": str(exc)}
                continue
            got.update(errors(reference, got["text"]))
            got["realtime"] = round(results["duration"] / got["seconds"], 1) if got["seconds"] else None
            results[name] = got
    print(f"{'движок':16} {'WER %':>7} {'CER %':>7} {'с':>7} {'× реального':>12} {'МБ':>7}")
    for name, got in results.items():
        if not isinstance(got, dict):
            continue
        if "problem" in got:
            print(f"{name:16} не запустился: {got['problem']}")
        else:
            print(f"{name:16} {got['wer']:7.2f} {got['cer']:7.2f} {got['seconds']:7.1f} {got['realtime'] or 0:12.1f} {got['peak_mb'] or '—':>7}")
    if args.out:
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
