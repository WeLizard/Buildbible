"""Speech to text, local and offline — the part that needs the speech library.

A separate program on purpose: BuildBible starts it with the Python that has the library and a
model (the owner names both), so BuildBible itself needs neither. It imports nothing from
BuildBible and nothing outside the standard library except the speech library, in ``main``.

Two engines read the same sound and leave the same files:

  python -I speech_worker.py --audio FILE --model DIR --out DIR [--features 64] [--threads 4] [--words-per-line 7]
  python -I speech_worker.py --engine tinyasr --audio FILE --model DIR --out DIR [--lang ru] [--words-per-line 7]

* ``sherpa-ctc`` (the default): a CTC model of sherpa-onnx, a folder with one ``.onnx`` file and ``tokens.txt``.
  Long sound is cut into pieces of about 18 seconds at the quietest moment, because the model works on short
  segments.
* ``tinyasr``: TinyASR (github.com/dkaraush/tinyasr, Apache-2.0), its WebAssembly build run by the ``wasmtime``
  package — no GPU and no compiler needed. The folder holds ``tinyasr.wasm``, ``asr.tzf``, ``vad.onnx`` and,
  for paragraphs, ``para.tpar`` (unpacked). It cuts the sound itself and gives words with punctuation.

``FILE`` is plain sound: one channel, 16000 samples a second, signed 16-bit, low byte first (the caller
makes it from any recording). Writes ``transcript.txt``, ``transcript.json`` (the text and every word with
its start and end in seconds; ``after`` — a line or paragraph break after the word) and ``subtitles.srt``
into ``--out``. Prints ``PROGRESS <done> <of>`` lines; a failure is one ``ERROR: …`` line and exit code 2.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from array import array
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

RATE = 16000
WINDOW = int(0.05 * RATE)  # the cut goes into the quietest 50 ms


def quietest(samples: Sequence[int], start: int, end: int, window: int = WINDOW) -> int:
    """The middle of the quietest ``window`` samples between ``start`` and ``end``."""
    end = min(end, len(samples))
    if end - start <= window:
        return (start + end) // 2
    energy = sum(samples[i] * samples[i] for i in range(start, start + window))
    best, at = energy, start
    for i in range(start + 1, end - window + 1):
        gone, come = samples[i - 1], samples[i + window - 1]
        energy += come * come - gone * gone
        if energy < best:
            best, at = energy, i
    return at + window // 2


def pieces(read: Callable[[int], Sequence[int]], low: float = 14.0, high: float = 22.0,
           rate: int = RATE) -> Iterator[Tuple[int, Sequence[int]]]:
    """(first sample, samples) of each piece. ``read(n)`` gives up to ``n`` next samples, empty at the end.
    A piece is ``low``..``high`` seconds long; the last one is whatever is left."""
    buffer: array = array("h")
    first, ended = 0, False
    low_n, high_n = int(low * rate), int(high * rate)
    while True:
        while not ended and len(buffer) <= high_n:
            more = read(rate * 30)
            if len(more):
                buffer.extend(more)
            else:
                ended = True
        if len(buffer) <= high_n:
            if len(buffer):
                yield first, buffer
            return
        cut = quietest(buffer, low_n, high_n)
        yield first, buffer[:cut]
        buffer = buffer[cut:]
        first += cut


def words_of(tokens: Sequence[str], stamps: Sequence[float], shift: float) -> List[dict]:
    """Words with their start and end: the model gives letters (or word parts) with times, a blank ends a word."""
    words, current, begin, end = [], "", 0.0, 0.0
    for token, at in zip(tokens, stamps):
        if token.strip() == "":
            if current:
                words.append({"word": current, "start": round(begin + shift, 3), "end": round(end + shift, 3)})
                current = ""
            continue
        if not current:
            begin = at
        current += token
        end = at
    if current:
        words.append({"word": current, "start": round(begin + shift, 3), "end": round(end + shift, 3)})
    return words


def clock(seconds: float) -> str:
    millis = max(0, int(round(seconds * 1000)))
    hours, rest = divmod(millis, 3600000)
    minutes, rest = divmod(rest, 60000)
    return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d},{rest % 1000:03d}"


def subtitles(words: Sequence[dict], per_line: int = 7) -> str:
    """Subtitles in the common SubRip form, ``per_line`` words on a line."""
    blocks = []
    step = max(1, per_line)
    for at in range(0, len(words), step):
        group = words[at:at + step]
        end = group[-1]["end"] + 0.3  # the line stays a moment after its last word…
        if at + step < len(words):
            end = max(group[-1]["end"], min(end, words[at + step]["start"]))  # …but not into the next line
        blocks.append(f"{len(blocks) + 1}\n{clock(group[0]['start'])} --> {clock(end)}\n"
                      f"{' '.join(w['word'] for w in group)}\n")
    return "\n".join(blocks)


def model_files(folder: str) -> Tuple[str, str]:
    """The model and its token list in the owner's folder."""
    tokens = os.path.join(folder, "tokens.txt")
    if not os.path.isfile(tokens):
        raise ValueError("в папке модели нет файла tokens.txt")
    models = sorted(name for name in os.listdir(folder) if name.lower().endswith(".onnx"))
    if len(models) != 1:
        raise ValueError("в папке модели должен быть ровно один файл .onnx, найдено: " + (", ".join(models) or "ни одного"))
    return os.path.join(folder, models[0]), tokens


def transcribe(recognizer, read: Callable[[int], Sequence[int]], total: int,
               progress: Callable[[int, int], None]) -> Tuple[str, List[dict], int]:
    """Text, words and the number of samples heard. ``recognizer`` is the speech library's offline
    recognizer (or anything with ``create_stream`` and ``decode_stream``)."""
    texts, words, heard = [], [], 0
    for first, samples in pieces(read):
        stream = recognizer.create_stream()
        stream.accept_waveform(RATE, [value / 32768.0 for value in samples])
        recognizer.decode_stream(stream)
        result = stream.result
        texts.append(str(result.text).strip())
        words += words_of(list(result.tokens), list(result.timestamps), first / RATE)
        heard = first + len(samples)
        progress(heard, total)
    return " ".join(text for text in texts if text), words, heard


# ---- TinyASR ------------------------------------------------------------------------------------------------------

TINY_FILES = ("tinyasr.wasm", "asr.tzf", "vad.onnx")  # and para.tpar, when it is there
TINY_CHUNK = RATE * 10   # samples given at a time
ERR = 512                # room for its reason of a failure


def add_words(items: Sequence[dict], words: List[dict]) -> None:
    """TinyASR's pieces → words: ``{"text", "start", "end"}`` with the punctuation on the word; ``join`` glues a
    piece to the word before it; a piece of line breaks only (its paragraphs) marks the word before it."""
    for item in items:
        text = str(item.get("text", ""))
        if not text.strip():
            if words and "\n" in text:
                words[-1]["after"] = "\n\n" if text.count("\n") > 1 or words[-1].get("after") else "\n"
            continue
        start, end = float(item["start"]), float(item["end"])
        end = max(start, end)
        parts = text.split()
        if item.get("join") and words and not words[-1].get("after") and not text[:1].isspace():
            # glued to the word before: the first part, over the time the whole piece takes if it is alone
            first = parts.pop(0)
            share = (end - start) * len(first) / sum(map(len, [first] + parts)) if parts else end - start
            words[-1]["word"] += first
            words[-1]["end"] = round(max(words[-1]["end"], start + share), 3)
            start += share
        size = sum(map(len, parts))
        for part in parts:  # a piece of several words: each its share of the time, by its length
            share = (end - start) * len(part) / size if size else 0.0
            words.append({"word": part, "start": round(start, 3), "end": round(start + share, 3)})
            start, size = start + share, size - len(part)


def text_of(words: Sequence[dict]) -> str:
    """The words as one text: a space between them, or the line break the engine put after a word."""
    parts: List[str] = []
    for at, word in enumerate(words):
        parts.append(word["word"])
        if at + 1 < len(words):
            parts.append(word.get("after") or " ")
    return "".join(parts)


class TinyAsr:
    """TinyASR's WebAssembly build: its C API (``include/tinyasr.h``), the memory of the module filled from here.
    ``wasmtime`` is the package; a test gives its own stand-in."""

    def __init__(self, folder: str, lang: str, beam: int = 0, wasmtime: Any = None):
        for name in TINY_FILES:
            if not os.path.isfile(os.path.join(folder, name)):
                raise ValueError(f"в папке модели TinyASR нет файла {name}: скачайте модель заново")
        if wasmtime is None:
            try:
                import wasmtime  # type: ignore[no-redef]
            except ImportError:
                raise ValueError("в этом Python нет пакета wasmtime, которым работает TinyASR") from None
        wt = wasmtime
        engine = wt.Engine(wt.Config())
        self.store = wt.Store(engine)
        module = wt.Module.from_file(engine, os.path.join(folder, "tinyasr.wasm"))
        linker = wt.Linker(engine)
        began = time.perf_counter()
        for wanted in module.imports:
            if (wanted.module, wanted.name) != ("env", "now"):
                raise ValueError(f"программа TinyASR просит неизвестное: {wanted.module}.{wanted.name}")
        linker.define_func("env", "now", wt.FuncType([], [wt.ValType.f64()]), lambda: time.perf_counter() - began)
        found = linker.instantiate(self.store, module).exports(self.store)
        self.memory = found["memory"]
        self.call = lambda name, *args: found[name](self.store, *(_i32(a) if isinstance(a, int) else a for a in args))
        self.err = self.alloc(ERR)
        self.clear()
        self.models = self.f = 0
        self.models = self._load(folder)
        lang_at = self.text(lang)
        self.clear()
        self.f = _u32(self.call("tinyasr_file_new", self.models, lang_at, beam, self.err, ERR))
        self.call("tinyasr_dealloc", lang_at, len(lang.encode()) + 1)
        if not self.f:
            raise ValueError("TinyASR не начал распознавание: " + (self.string(self.err) or f"язык {lang} не знает"))
        self.pcm = self.alloc(TINY_CHUNK * 4)

    def alloc(self, size: int) -> int:
        at = _u32(self.call("tinyasr_alloc", size))
        if not at:
            raise ValueError("программе TinyASR не хватило памяти")
        return at

    def clear(self) -> None:
        """An empty error text before a call: the library writes one only when it has something to say."""
        self.memory.write(self.store, b"\0", self.err)

    def put(self, data: bytes) -> int:
        at = self.alloc(len(data))
        self.memory.write(self.store, data, at)
        return at

    def text(self, words: str) -> int:
        return self.put(words.encode("utf-8") + b"\0")

    def string(self, at: int) -> str:
        """A NUL-ended string of the module's memory."""
        at, out = _u32(at), bytearray()
        size = self.memory.data_len(self.store)
        while at < size:
            block = self.memory.read(self.store, at, min(size, at + 65536))
            end = block.find(0)
            if end >= 0:
                out += block[:end]
                break
            out += block
            at += len(block)
        return out.decode("utf-8", "replace")

    def _load(self, folder: str) -> int:
        def read(name: str) -> bytes:
            with open(os.path.join(folder, name), "rb") as stream:
                return stream.read()

        asr, vad = read("asr.tzf"), read("vad.onnx")
        asr_at, vad_at = self.put(asr), self.put(vad)
        models = _u32(self.call("tinyasr_load", asr_at, len(asr), vad_at, len(vad), self.err, ERR))
        self.call("tinyasr_dealloc", asr_at, len(asr))
        self.call("tinyasr_dealloc", vad_at, len(vad))
        if not models:
            raise ValueError("TinyASR не прочитал модель: " + self.string(self.err))
        if os.path.isfile(os.path.join(folder, "para.tpar")):
            para = read("para.tpar")
            para_at = self.put(para)
            self.clear()
            done = self.call("tinyasr_set_para", models, para_at, len(para), self.err, ERR)
            self.call("tinyasr_dealloc", para_at, len(para))
            if not done:
                raise ValueError("TinyASR не прочитал модель абзацев: " + self.string(self.err))
        return models

    def push(self, samples: Sequence[int]) -> None:
        floats = array("f", (value / 32768.0 for value in samples))
        if sys.byteorder == "big":
            floats.byteswap()
        self.memory.write(self.store, floats.tobytes(), self.pcm)
        self.call("tinyasr_file_push", self.f, self.pcm, len(samples))

    def finish(self) -> None:
        self.call("tinyasr_file_finish", self.f)

    def next(self) -> Optional[List[dict]]:
        at = self.call("tinyasr_file_next", self.f)
        return json.loads(self.string(at)) if at else None

    def position(self) -> float:
        return float(self.call("tinyasr_file_position", self.f))

    def close(self) -> None:
        if self.f:
            self.call("tinyasr_file_free", self.f)
        if self.models:
            self.call("tinyasr_free", self.models)
        self.f = self.models = 0


def peak_mb() -> Optional[int]:
    """The most memory this program held, in MB, as the system counted it; None where it cannot say. Asked of the program
    itself: the python.exe of a virtual environment on Windows only starts the real one, and its own number is a launcher's."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):   # PROCESS_MEMORY_COUNTERS
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak", ctypes.c_size_t), ("now", ctypes.c_size_t),
                            *((name, ctypes.c_size_t) for name in ("a", "b", "c", "d", "e", "f"))]
            kernel = ctypes.WinDLL("kernel32")
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            found = Counters(cb=ctypes.sizeof(Counters))
            if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(found), found.cb):
                return None
            return round(found.peak / 2**20)
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss   # kilobytes on Linux, bytes on macOS
        return round(peak / 2**20 if sys.platform == "darwin" else peak / 1024)
    except (ImportError, OSError, AttributeError, ValueError):
        return None


def _u32(value: int) -> int:
    return value & 0xFFFFFFFF


def _i32(value: int) -> int:
    """An address or a size as the module's 32-bit numbers are given: with a sign."""
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value >= 1 << 31 else value


def transcribe_tiny(asr: Any, read: Callable[[int], Sequence[int]], total: int,
                    progress: Callable[[int, int], None]) -> Tuple[str, List[dict], int]:
    """Text, words and the number of samples heard. ``asr`` is a ``TinyAsr`` (or anything with push, next,
    finish and position)."""
    words: List[dict] = []
    heard = 0

    def drain() -> None:
        while True:
            items = asr.next()
            if items is None:
                return
            add_words(items, words)

    while True:
        samples = read(TINY_CHUNK)
        if not len(samples):
            break
        asr.push(samples)
        heard += len(samples)
        drain()
        progress(min(heard, max(0, int(asr.position() * RATE))), total)
    asr.finish()
    drain()
    progress(total, total)
    return text_of(words), words, heard


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("sherpa-ctc", "tinyasr"), default="sherpa-ctc")
    parser.add_argument("--audio", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--features", type=int, default=80)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--lang", default="ru")
    parser.add_argument("--beam", type=int, default=0)
    parser.add_argument("--words-per-line", type=int, default=7)
    parser.add_argument("--title", default="")
    args = parser.parse_args(argv)
    out = sys.stdout
    try:
        out.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass
    asr = None
    try:
        if args.engine == "tinyasr":
            asr = TinyAsr(args.model, args.lang, args.beam)
            run, name = (lambda read, total, progress: transcribe_tiny(asr, read, total, progress)), "TinyASR"
        else:
            try:
                import sherpa_onnx
            except ImportError:
                raise ValueError("в этом Python нет библиотеки распознавания речи (sherpa-onnx)") from None
            model, tokens = model_files(args.model)
            recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
                model=model, tokens=tokens, feature_dim=args.features, num_threads=args.threads,
                sample_rate=RATE, decoding_method="greedy_search", provider="cpu")
            run, name = (lambda read, total, progress: transcribe(recognizer, read, total, progress)), os.path.basename(model)
        total = os.path.getsize(args.audio) // 2
        began = time.perf_counter()

        with open(args.audio, "rb") as sound:
            def read(count: int) -> Sequence[int]:
                block = array("h")
                data = sound.read(count * 2)
                block.frombytes(data[:len(data) // 2 * 2])
                if sys.byteorder == "big":
                    block.byteswap()
                return block

            def progress(done: int, of: int) -> None:
                print(f"PROGRESS {done} {of}", file=out, flush=True)

            text, words, heard = run(read, total, progress)
        os.makedirs(args.out, exist_ok=True)
        report: Dict[str, Any] = {"duration": round(heard / RATE, 2), "model": args.title or name,
                                  "seconds": round(time.perf_counter() - began, 2), "peak_mb": peak_mb(), "text": text, "words": words}
        if args.engine == "tinyasr":
            report["language"] = args.lang

        def write(name: str):  # the same line endings on every system
            return open(os.path.join(args.out, name), "w", encoding="utf-8", newline="\n")

        with write("transcript.json") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=1)
        with write("transcript.txt") as stream:
            stream.write(text + "\n")
        with write("subtitles.srt") as stream:
            stream.write(subtitles(words, args.words_per_line))
        print(f"DONE {len(words)}", file=out, flush=True)
        return 0
    except Exception as exc:  # one plain line for the job's record instead of a traceback
        print(f"ERROR: {exc}", file=out, flush=True)
        return 2
    finally:
        if asr is not None:
            asr.close()


if __name__ == "__main__":
    sys.exit(main())
