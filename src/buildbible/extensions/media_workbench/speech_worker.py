"""Speech to text, local and offline — the part that needs the speech library.

A separate program on purpose: BuildBible starts it with the Python that has the library and a
model (the owner names both), so BuildBible itself needs neither. It imports nothing from
BuildBible and nothing outside the standard library except the speech library, in ``main``.

  python -I speech_worker.py --audio FILE --model DIR --out DIR [--features 64] [--threads 4] [--words-per-line 7]

``FILE`` is plain sound: one channel, 16000 samples a second, signed 16-bit, low byte first (the caller
makes it from any recording). Long sound is cut into pieces of about 18 seconds at the quietest
moment, because the model works on short segments. Writes ``transcript.txt``, ``transcript.json``
(the text and every word with its start and end in seconds) and ``subtitles.srt`` into ``--out``.
Prints ``PROGRESS <done> <of>`` lines; a failure is one ``ERROR: …`` line and exit code 2.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from array import array
from typing import Callable, Iterator, List, Sequence, Tuple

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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--features", type=int, default=80)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--words-per-line", type=int, default=7)
    parser.add_argument("--title", default="")
    args = parser.parse_args(argv)
    out = sys.stdout
    try:
        out.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass
    try:
        try:
            import sherpa_onnx
        except ImportError:
            raise ValueError("в этом Python нет библиотеки распознавания речи (sherpa-onnx)") from None
        model, tokens = model_files(args.model)
        recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=model, tokens=tokens, feature_dim=args.features, num_threads=args.threads,
            sample_rate=RATE, decoding_method="greedy_search", provider="cpu")
        total = os.path.getsize(args.audio) // 2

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

            text, words, heard = transcribe(recognizer, read, total, progress)
        os.makedirs(args.out, exist_ok=True)
        report = {"duration": round(heard / RATE, 2), "model": args.title or os.path.basename(model),
                  "text": text, "words": words}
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


if __name__ == "__main__":
    sys.exit(main())
