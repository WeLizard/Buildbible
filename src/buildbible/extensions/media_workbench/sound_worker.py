"""Sounds and music from a text description with Stable Audio 3, run in the Python that has it and torch.

A standalone program: a job of «Звуки и музыка» (``extensions/workbench/sound.py``) starts it through
``jobs.run_program``, so cancelling the job stops it. BuildBible itself imports neither the model's package nor torch.
It works offline only: the weights must already be in the Hugging Face cache, and any network connection is refused.
Lines on stdout: ``PROGRESS <stage>`` while it works, ``UNFIT: <why>`` when the request cannot be done with this
recording, ``ERROR: <reason>`` when something broke.

With ``--sample`` and ``--part A B`` it makes only these seconds of a recording anew and keeps the rest of it as it was,
sample for sample, in the recording's own rate, channels and depth.
Every take is looked over before it is written: ``takes.json`` says where its sound begins and whether its end is cut off.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path

TAGS = {"small-sfx": "TrackType: SFX", "small-music": "TrackType: Music, VocalType: Instrumental"}  # the model's own prompt guide
PEAK = 10 ** (-1 / 20)     # −1 dBFS: the take keeps its own dynamics, no compressor
QUIET = 10 ** (-42 / 20)   # quieter than this against the loudest moment is silence before the sound
CUT = 10 ** (-20 / 20)     # louder than this in the last moment: the sound did not end, it was cut
AROUND = 110.0             # seconds of a recording the model hears at once: it holds two minutes


class Unfit(ValueError):
    """The request does not suit this recording; the words are for the owner."""


def _say(line: str) -> None:
    print(line, flush=True)


def _no_network(*_args, **_kwargs):
    raise RuntimeError("сеть отключена: нужны уже скачанные веса Stable Audio 3")


def look_over(take, rate: int, trim: bool):
    """The take ready to write and what is worth saying of it. ``take``: channels × samples, floats."""
    import numpy as np

    loud = np.abs(take).max(axis=0)
    peak = float(loud.max()) if loud.size else 0.0
    if peak < 1e-4:
        return take, {"silent": True, "begins": 0.0, "cut": False}
    first = int(np.argmax(loud > peak * QUIET))
    if trim:  # an effect starts with the event it is tied to; five milliseconds are left before it
        first = max(0, first - int(rate * 0.005))
        take, loud, first = take[:, first:], loud[first:], 0
    tail = loud[-max(1, int(rate * 0.05)):]
    said = {"silent": False, "begins": round(first / rate, 3), "cut": bool(tail.max() > peak * CUT), "seconds": round(take.shape[1] / rate, 3)}
    fade = min(int(rate * 0.015), take.shape[1])
    take = take.copy()
    take[:, take.shape[1] - fade:] *= np.linspace(1.0, 0.0, fade)  # no click at the end
    return take / peak * PEAK, said


def window(length: float, start: float, end: float):
    """Seconds of a recording to give the model so that ``start``–``end`` have as much around them as it can hear."""
    def said(x: float) -> str:
        return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")

    if start >= length or end > length + 0.05:
        raise Unfit(f"В записи {said(length)} с, а переделать просят с {said(start)} по {said(end)}: поправьте секунды")
    end = min(end, length)
    if end - start < 0.05:
        raise Unfit(f"До конца записи остаётся меньше пяти сотых секунды: она длится {said(length)} с")
    if length <= AROUND:
        return 0.0, length
    first = min(max(0.0, (start + end - AROUND) / 2), length - AROUND)
    return first, first + AROUND


def as_channels(take, count: int):
    """A take of the model, two channels, in as many as the recording has."""
    if count == take.shape[0]:
        return take
    if count == 1:
        return take.mean(axis=0, keepdims=True)
    raise Unfit(f"В записи каналов: {count}. Переделать кусок можно у моно и стерео")


def put_back(original, made, rate: int, start: float, end: float):
    """``original`` with the seconds ``start``–``end`` taken from ``made``, the two joined over twenty milliseconds."""
    import numpy as np

    length = min(original.shape[1], made.shape[1])
    a, b, soft = int(start * rate), min(int(end * rate), length), max(1, int(rate * 0.02))
    weight = np.zeros(length)
    weight[a:b] = 1.0
    if a > 0:
        n = min(soft, a)
        weight[a - n:a] = np.linspace(0.0, 1.0, n)
    if b < length:
        n = min(soft, length - b)
        weight[b:b + n] = np.linspace(1.0, 0.0, n)
    out = original.copy()
    out[:, :length] = original[:, :length] * (1 - weight) + made[:, :length] * weight
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stable Audio 3: описание → дубли WAV (офлайн, только CUDA)")
    parser.add_argument("--model", required=True, choices=sorted(TAGS))
    parser.add_argument("--out", required=True, type=Path, help="папка для take_1.wav …")
    parser.add_argument("--prompt", required=True, help="описание по-английски")
    parser.add_argument("--duration", required=True, type=float)
    parser.add_argument("--takes", required=True, type=int)
    parser.add_argument("--sample", type=Path, help="запись, у которой переделать кусок")
    parser.add_argument("--part", type=float, nargs=2, metavar=("A", "B"))
    args = parser.parse_args(argv)
    if bool(args.sample) != bool(args.part):
        parser.error("--sample and --part go together")
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        os.environ[name] = "1"
    # Defence in depth: no connection even if a cache loader ignores the offline flags.
    socket.socket.connect = _no_network
    socket.socket.connect_ex = _no_network
    socket.create_connection = _no_network
    try:
        _say("PROGRESS loading")
        import soundfile

        whole, given, duration = None, {}, args.duration
        if args.sample:  # what cannot be done is said before the model is loaded
            whole, own_rate = soundfile.read(str(args.sample), dtype="float64", always_2d=True)
            whole = whole.T
            if whole.shape[0] > 2:
                as_channels(whole[:2], whole.shape[0])
            begins, ends = window(whole.shape[1] / own_rate, *args.part)
            heard = whole[:, int(begins * own_rate):int(ends * own_rate)]
            duration = heard.shape[1] / own_rate
            part = args.part[0] - begins, min(args.part[1] - begins, duration)
            depth = soundfile.info(str(args.sample)).subtype
        import torch
        from stable_audio_3 import StableAudioModel

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA недоступна в этом Python")
        if whole is not None:
            given = {"inpaint_audio": (own_rate, torch.from_numpy(heard.astype("float32"))),
                     "inpaint_mask_start_seconds": part[0], "inpaint_mask_end_seconds": part[1]}
        model = StableAudioModel.from_pretrained(args.model, device="cuda")
        _say("PROGRESS generating")
        prompt = args.prompt if "TrackType:" in args.prompt else f"{TAGS[args.model]}, {args.prompt}"
        made = model.generate(prompt=prompt, duration=duration, batch_size=args.takes, **given).float().cpu().numpy()
        rate = model.model.sample_rate
        _say("PROGRESS writing")
        args.out.mkdir(parents=True, exist_ok=True)
        if whole is not None and own_rate != rate:  # the new seconds take the recording's rate, not the other way round
            import torchaudio

            made = torchaudio.functional.resample(torch.from_numpy(made), rate, own_rate).numpy()
        said = []
        for index, take in enumerate(made, 1):
            if whole is not None:
                anew, first = whole.copy(), int(begins * own_rate)
                anew[:, first:first + heard.shape[1]] = put_back(heard, as_channels(take, whole.shape[0]), own_rate, *part)
                take, rate = anew, own_rate
                note = {"silent": False, "begins": 0.0, "cut": False, "seconds": round(take.shape[1] / rate, 3)}
            else:
                take, note = look_over(take, rate, trim=args.model == "small-sfx")
            kept = whole is not None and soundfile.check_format("WAV", depth)
            soundfile.write(str(args.out / f"take_{index}.wav"), take.T, rate, subtype=depth if kept else "PCM_16")
            said.append(note)
        (args.out / "takes.json").write_text(json.dumps(said), encoding="utf-8")
        _say("PROGRESS done")
        return 0
    except Unfit as error:
        _say(f"UNFIT: {error}")
        return 2
    except Exception as error:  # the job shows this reason to the owner
        _say(f"ERROR: {type(error).__name__}: {str(error)[:500]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
