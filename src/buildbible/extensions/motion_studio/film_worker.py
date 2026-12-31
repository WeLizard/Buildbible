"""Frame-accurate dance photography. A jobs.run_program child, never an HTTP service.

No third-party packages are imported by the host. A fresh browser receives only the
embedded GLB, the bench modules below and the Studio's own three.js. No network.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ORIGIN = "https://motion.invalid"
LOCAL = ["-protocol_whitelist", "file", "-format_whitelist",
         "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,ogg,wav,flac,mp3,aac,aiff,asf,mpegts"]
CHUNK = 768 * 1024


def progress(ratio: float, words: str) -> None:
    print(f"[progress] {ratio:.3f} {words}", flush=True)


def wait_room() -> None:
    # The outer job already owns the GPU slot. Recheck before each costly stage.
    from buildbible.onboarding import heavy
    while True:
        load = heavy.measure()
        busy = heavy.shortage(heavy.Known(heavy.Needs()), load)
        if not busy and not any(used > heavy.LIMIT * total for used, total in load.cards if total):
            return
        time.sleep(2)


def browser_path() -> str:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        bundled = Path(pw.chromium.executable_path)
        if bundled.is_file():
            return str(bundled)
    for name in ("chrome", "msedge", "chromium", "chromium-browser", "google-chrome"):
        exe = shutil.which(name)
        if exe:
            return str(Path(exe).resolve())
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(key):
            for sub in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                exe = Path(os.environ[key]) / sub
                if exe.is_file():
                    return str(exe)
    raise RuntimeError("Установленный Chromium, Chrome или Edge не найден.")


def assets() -> dict[str, Path]:
    root = HERE.parents[1] / "web/vendor/three"
    files = {f"/vendor/three/{name}": root / name
             for name in ("three.module.js", "loaders/GLTFLoader.js", "utils/BufferGeometryUtils.js")}
    for name in ("film-scene", "film-time", "film-camera", "film-light", "film-motion", "rig", "faces", "facelang", "facespot"):
        files[f"/{name}.mjs"] = HERE / "ui/bench" / f"{name}.mjs"
    if missing := [key for key, path in files.items() if not path.is_file()]:
        raise RuntimeError("В сборке ББ нет файлов съёмки " + ", ".join(missing))
    return files


def model_check(model: Path) -> int:
    size = model.stat().st_size
    with model.open("rb") as stream:
        header = stream.read(20)
        if len(header) != 20 or size > 512 * 1024**2:
            raise ValueError("Нужен GLB с анимацией до 512 МБ.")
        magic, version, length, chunk, tag = struct.unpack("<4sIII4s", header)
        if (magic, version, length, tag) != (b"glTF", 2, size, b"JSON") or chunk > min(size - 20, 32 * 1024**2):
            raise ValueError("Нужен целый бинарный GLB версии 2.")
        doc = json.loads(stream.read(chunk))
    if not doc.get("meshes") or not doc.get("animations"):
        raise ValueError("Нужен GLB с сеткой персонажа и анимацией. Перенесите движение со скелета на персонажа.")
    for kind in ("buffers", "images"):
        for item in doc.get(kind, []):
            if "uri" in item and not item["uri"].startswith("data:"):
                raise ValueError("Упакуйте внешние файлы внутрь GLB.")
    return size


def prepare(page, model: Path, size: int, p: dict, width: int, height: int) -> dict:
    files = assets()

    def route(request):
        url = urlsplit(request.request.url)
        if url.scheme != "https" or url.netloc != "motion.invalid":
            request.abort()
        elif url.path == "/":
            request.fulfill(content_type="text/html", body="<body></body>", headers={
                "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src blob: data:; img-src blob: data:; style-src 'unsafe-inline'"})
        elif url.path in files:
            request.fulfill(path=files[url.path], content_type="application/javascript")
        else:
            request.abort()

    page.route("**/*", route)
    page.goto(ORIGIN + "/")
    page.evaluate("n => { window.bytes = new Uint8Array(n) }", size)
    # No devtools message contains the whole GLB: the transport has a message size limit.
    with model.open("rb") as data:
        offset = 0
        while raw := data.read(CHUNK):
            page.evaluate("""([pos, part]) => {
                const b = atob(part);
                for (let i=0; i<b.length; i++) bytes[pos+i] = b.charCodeAt(i);
            }""", [offset, base64.b64encode(raw).decode("ascii")])
            offset += len(raw)
    progress(.12, "Определяю границы движения и планы камеры")
    return page.evaluate("""async ([p,w,h]) => {
        const {prepare} = await import('/film-scene.mjs');
        const a = bytes.buffer;
        delete window.bytes;
        return await prepare(a,p,w,h);
    }""", [p, width, height])


def resolution(p: dict) -> tuple[int, int, int, int]:
    short = {"draft": 360, "hd": 720, "master": 1080}[p["quality"]]
    long = short * 16 // 9
    w, h = {"portrait": (short, long), "landscape": (long, short), "square": (short, short)}[p["format"]]
    return (w, h, w * 4 // 3, h * 4 // 3) if p["quality"] == "master" else (w, h, w, h)


def run(args: list, seconds: int) -> bytes:
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace")[-600:] or "Ошибка обработки медиа.")
    return result.stdout


def audio_track(ff: list, src: str | None, p: dict, meta: dict, scratch: Path) -> tuple[list, list[float]]:
    count, fps, duration = meta["frames"], p["fps"], meta["duration"]
    if not src:
        if p["audio_start_s"] or p["audio_fade_s"]:
            raise ValueError("Для настроек музыки нужна звуковая дорожка.")
        return [], [0.] * count
    wait_room()
    progress(.18, "Сверяю длину музыки и огибающую баса")
    pcm = scratch / "sound.pcm"
    at = p["audio_start_s"]
    span = ["-map", "0:a:0", "-t", f"{duration:.9f}"]
    fade = p["audio_fade_s"]
    tail = ["-af", f"afade=t=out:st={duration - fade:.9f}:d={fade}"] if fade else []
    # The two outputs use exactly the same window and clock. No tempo changes to the soundtrack.
    levels = run([*ff, *LOCAL, "-ss", str(at), "-i", src, *span, *tail, "-ar", "48000", "-ac", "2",
                  "-f", "s16le", str(pcm), *span, "-af", "highpass=f=40,lowpass=f=155",
                  "-ar", "1200", "-ac", "1", "-f", "s16le", "pipe:1"], 180)
    available = pcm.stat().st_size / (48000 * 4)
    if available < duration - min(.025, 1 / fps):
        raise ValueError(f"После точки входа осталось {available:.3f} с звука, нужно {duration:.3f} с. Уменьшите отрезок.")
    values = array("h", levels)
    if sys.byteorder == "big":
        values.byteswap()
    rms = []
    for i in range(count):
        j = round(i * 1200 / fps)
        rms.append(math.sqrt(sum(x * x for x in values[max(j - 55, 0):j + 55])))
    order = sorted(rms)
    low, high = order[int(.28 * count)], order[int(.97 * count)]
    env = [min(1., max(0., (x - low) / max(1., high - low))) for x in rms]
    for i in range(1, count):
        env[i] = max(env[i], env[i - 1] * (.8 ** (30 / fps)))
    signal = [.25 * env[max(0, i - 1)] + .55 * v + .20 * env[min(i + 1, count - 1)] for i, v in enumerate(env)]
    return ["-f", "s16le", "-ar", "48000", "-ac", "2", "-i", str(pcm)], signal


def encode(page, ff: list, meta: dict, audio: list, levels: list[float], dest: Path, p: dict) -> None:
    fps, frames = p["fps"], meta["frames"]
    scale = (f"scale={meta['width']}:{meta['height']}:flags=lanczos+accurate_rnd:out_color_matrix=bt709:out_range=tv,"
             "setparams=color_trc=iec61966-2-1:color_primaries=bt709:colorspace=bt709")
    args = [*ff, "-f", "image2pipe", "-vcodec", "png", "-framerate", str(fps), "-i", "pipe:0",
            *audio, "-map", "0:v:0"]
    if audio:
        args += ["-map", "1:a:0", "-af", f"apad,atrim=end_sample={round(frames * 48000 / fps)}",
                 "-c:a", "aac", "-b:a", "256k"]
    crf = {"draft": "20", "hd": "17", "master": "14"}[p["quality"]]
    args += ["-vf", scale, "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "iec61966-2-1",
             "-c:v", "libx264", "-threads", "2", "-preset", "fast" if p["quality"] == "master" else "veryfast",
             "-crf", crf, "-pix_fmt", "yuv420p", "-bsf:v", "h264_metadata=transfer_characteristics=13",
             "-movflags", "+faststart", str(dest)]
    wait_room()
    # The outer jobs.run_program manages the whole tree and its timeout/cancellation.
    with (dest.parent / "encode.log").open("w+b") as log:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL)
        try:
            last = 0.
            for index in range(frames):
                if time.monotonic() - last > 1:
                    progress(.22 + .68 * index / frames, f"Съёмка, кадр {index + 1} из {frames}")
                    last = time.monotonic()
                shot = page.evaluate("opts => window.draw(opts)", [index, levels[index]])
                proc.stdin.write(base64.b64decode(shot, validate=True))
            proc.stdin.close()
            if proc.wait(timeout=120):
                raise BrokenPipeError()
        except BrokenPipeError:
            log.seek(0)
            raise ValueError("Ошибка записи MP4. " + log.read().decode("utf-8", "replace")[-500:]) from None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()


def verify(probe: str, video: Path, meta: dict, audio: bool, fps: int) -> None:
    wait_room()
    progress(.92, "Проверяю кадры, длительность и дорожки записанного MP4")
    data = json.loads(run([probe, "-v", "error", "-show_streams", "-show_entries",
                           "packet=stream_index,pts_time", "-of", "json", str(video)], 90))
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    sound = [s for s in data["streams"] if s["codec_type"] == "audio"]
    pts = sorted(float(pkt["pts_time"]) for pkt in data["packets"] if pkt["stream_index"] == v["index"])
    if (len(pts) != meta["frames"] or any(abs(pt - i / fps) > .00001 for i, pt in enumerate(pts))
            or v["width"] != meta["width"] or v["height"] != meta["height"] or v["codec_name"] != "h264"
            or v.get("color_transfer") != "iec61966-2-1" or abs(float(v["duration"]) - meta["duration"]) > .001):
        raise ValueError("Проверка MP4 выявила расхождение кадров или параметров изображения.")
    if audio != bool(sound) or any(abs(float(s["duration"]) - meta["duration"]) > .003 or
                                   abs(float(s["start_time"])) > .002 for s in sound):
        raise ValueError("Звук в записанном ролике не совпал по времени с движением.")
    meta["audio"] = bool(sound)
    meta["fps"] = fps


def contact_sheet(ff: list, movie: Path, meta: dict, out: Path) -> None:
    wait_room()
    frames = meta["frames"]
    n = min(frames, 12)
    indices = sorted({round(i * (frames - 1) / (n - 1)) for i in range(n)})
    meta["sheet_frames"] = indices
    select = "+".join(f"eq(n,{i})" for i in indices)
    w = 238 if meta["width"] < meta["height"] else 340
    cols = min(4, n)
    filters = (f"select='{select}',scale={w}:-2:flags=lanczos,"
               f"tile={cols}x{math.ceil(n / cols)}:nb_frames={n}:padding=3:color=0x171820")
    # Decode through the last frame, not just the first GOP.
    run([*ff, "-xerror", "-i", str(movie), "-vf", filters, "-frames:v", "1",
         "-q:v", "2", "-threads", "1", str(out / "sheet.jpg")], 600)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def shoot(job: dict) -> None:
    from playwright.sync_api import sync_playwright
    model, p, out = Path(job["motion"]), job["params"], Path(job["out"])
    size = model_check(model)
    width, height, rw, rh = resolution(p)
    ff = [job["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-threads", "2", "-filter_threads", "1"]
    progress(.03, "Читаю персонажа и анимацию")
    with TemporaryDirectory(dir=out) as folder:
        scratch = Path(folder)
        movie = scratch / "take.mp4"
        exe = browser_path()
        wait_room()
        with sync_playwright() as pw:
            args = ["--disable-background-networking", "--enable-gpu"]
            if sys.platform == "win32":
                args.append("--use-angle=d3d11")
            browser = pw.chromium.launch(executable_path=exe, headless=True, args=args, chromium_sandbox=True)
            try:
                page = browser.new_page(viewport={"width": 640, "height": 640}, service_workers="block")
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text[:400]) if m.type == "error" else None)
                wait_room()
                meta = prepare(page, model, size, p, rw, rh)
                meta.update(width=width, height=height, render_width=rw, render_height=rh)
                audio, signal = audio_track(ff, job["audio"], p, meta, scratch)
                encode(page, ff, meta, audio, signal, movie, p)
                meta["motion"] = page.evaluate("window.finish()")
                if errors:
                    raise RuntimeError(errors[0])
            finally:
                browser.close()
        verify(job["ffprobe"], movie, meta, bool(audio), p["fps"])
        contact_sheet(ff, movie, meta, out)
        meta.update(sha256=digest(movie), motion_sha256=digest(model))
        if job["audio"]:
            meta["audio_start_s"] = p["audio_start_s"]
        movie.rename(out / f"film-{meta['sha256'][:12]}.mp4")
        for key, value in (("recipe", p), ("report", meta)):
            (out / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    progress(.99, "Ролик и лист кадров проверены")


if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[2]))
    try:
        if sys.argv[1:] == ["--check"]:
            assets()
            print(browser_path())
        else:
            shoot(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    except Exception as exc:
        print(f"ERROR: Ошибка съёмки. {str(exc)[:800]}", file=sys.stderr)
        sys.exit(1)
