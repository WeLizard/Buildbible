"""Speech that cannot be understood, from speech that can: the same voice, the same feeling, no words.

Two ways, for people in a game whose language the player does not know:

* a recording is cut into syllables, and inside each phrase they change places. The melody of the phrase, its rhythm and
  its loudness stay where they were (each syllable is brought to the pitch and length of the place it comes to), so a
  question still asks and an angry phrase is still angry;
* a text is written in another alphabet of sounds: every letter gives way to another of its kind, always the same one, so
  the same word always sounds the same and the listener begins to know it. A system voice then reads it.

  python -I babble.py --audio FILE.f32 --out FILE.wav [--seed 1] [--pitch 0] [--mix 1]

The sound comes as bare numbers: one channel, 24 000 a second, 32-bit floats.
A separate program, like the other workers: it needs numpy, BuildBible does not. ``nonsense`` needs nothing.
"""
from __future__ import annotations

import argparse
import random
import sys
import wave
from typing import Dict, List, Sequence, Tuple

RATE, HOP = 24000, 240                 # samples a second; a step of the measures is 10 ms
QUIET, PAUSE = 30.0, 0.16              # dB under the loud speech is silence; so long a silence ends a phrase
SHORT, LONG = 0.09, 0.34               # seconds: how long a syllable is

_KINDS = {
    "ru": [["а", "о", "у", "э", "ы", "и"], ["я", "ё", "ю", "е"], ["п", "т", "к"], ["б", "д", "г"], ["ф", "с", "ш", "х"], ["в", "з", "ж"], ["м", "н", "л", "р"], ["ц", "ч", "щ"]],
    "en": [["a", "e", "i", "o", "u"], ["p", "t", "k"], ["b", "d", "g"], ["f", "s", "h"], ["v", "z", "j"], ["m", "n", "l", "r"]],
}


def nonsense(text: str, seed: int = 1) -> str:
    """The text in a language that does not exist: letters of one kind change places, the same way everywhere."""
    pairs: Dict[str, str] = {}
    for name, kinds in _KINDS.items():
        dice = random.Random(f"{name}{seed}")
        for kind in kinds:
            order = kind[:]
            dice.shuffle(order)  # one circle through the whole kind: no letter stays itself
            pairs.update(zip(order, order[1:] + order[:1]))
    return "".join(pairs[c.lower()].upper() if c.isupper() and c.lower() in pairs else pairs.get(c, c) for c in text)


def shuffled(count: int, dice: random.Random) -> List[int]:
    """An order in which nobody stays in its place and nobody follows the one it followed before."""
    if count < 2:
        return list(range(count))
    best, least = None, None
    for _ in range(60):
        order = list(range(count))
        dice.shuffle(order)
        bad = sum(a == i for i, a in enumerate(order)) + 2 * sum(b == a + 1 for a, b in zip(order, order[1:]))
        if least is None or bad < least:
            best, least = order, bad
        if not bad:
            break
    return best


def read(path: str):
    import numpy as np
    x = np.fromfile(path, dtype="<f4").astype(np.float64)
    if len(x) < RATE // 5:
        raise ValueError("в файле нет звука")
    return x


def measures(x) -> Tuple["object", "object"]:
    """Every 10 ms: how loud (dB) and the pitch (0: no voice)."""
    import numpy as np
    n, half = len(x) // HOP, 480
    padded = np.concatenate([np.zeros(half), x, np.zeros(half * 3)])
    pieces = np.stack([padded[i * HOP:i * HOP + half * 2] for i in range(n)])
    loud = 10 * np.log10((pieces ** 2).mean(1) + 1e-10)
    wide = np.stack([padded[max(0, i * HOP - half // 2):max(0, i * HOP - half // 2) + half * 3] for i in range(n)])
    wide = (wide - wide.mean(1, keepdims=True)) * np.hanning(half * 3)
    power = np.abs(np.fft.rfft(wide, 4096, axis=1)) ** 2
    echo = np.fft.irfft(power, axis=1)
    window = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(half * 3), 4096)) ** 2)
    low, high = RATE // 420, RATE // 65
    echo = echo[:, :high + 1] / (echo[:, :1] + 1e-9) / (window[:high + 1] / window[0])
    lag = low + echo[:, low:].argmax(1)
    for i, best in enumerate(lag):  # a peak at half the way is the pitch itself, the found one is its double
        near = best // 2
        if near > low and echo[i, near - 2:near + 3].max() > 0.88 * echo[i, best]:
            lag[i] = near - 2 + echo[i, near - 2:near + 3].argmax()
    voiced = (echo[np.arange(n), lag] > 0.45) & (loud > np.percentile(loud, 95) - QUIET)
    pitch = np.where(voiced, RATE / lag, 0.0)
    for i in range(1, n - 1):  # a single step apart from both of its neighbours is a slip of the measure
        a, b, c = pitch[i - 1:i + 2]
        if b and a and c and abs(np.log2(b * b / (a * c))) > 0.5:
            pitch[i] = (a * c) ** 0.5
    return loud, pitch


def syllables(loud) -> List[List[Tuple[int, int]]]:
    """Phrases of syllables, [from, to) in steps: a syllable is a hill of loudness, a phrase ends with a pause."""
    import numpy as np
    top = np.percentile(loud, 95)
    speech = loud > top - QUIET
    gap, phrases, start = round(PAUSE * RATE / HOP), [], None
    last = 0
    for i, on in enumerate(speech):
        if on:
            if start is None:
                start = i
            last = i
        elif start is not None and i - last > gap:
            phrases.append((start, last + 1))
            start = None
    if start is not None:
        phrases.append((start, last + 1))
    kernel = np.hanning(7) / np.hanning(7).sum()
    smooth = np.convolve(np.pad(loud, 3, mode="edge"), kernel, "valid")
    short, long, out = round(SHORT * RATE / HOP), round(LONG * RATE / HOP), []
    for a, b in phrases:
        cuts = [a]
        dips = [i for i in range(a + short, b - short) if smooth[i] <= smooth[i - 1] and smooth[i] < smooth[i + 1]]
        for i in dips:
            peak = min(smooth[cuts[-1]:i + 1].max(), smooth[i:min(b, i + long)].max())
            if peak - smooth[i] >= 1.5 and i - cuts[-1] >= short:
                cuts.append(i)
        cuts.append(b)
        whole = [cuts[0]]
        for i in cuts[1:]:  # a hill too long for one syllable is cut at its lowest place
            while i - whole[-1] > long:
                x, y = whole[-1] + short, min(i - short, whole[-1] + long)
                if y <= x:
                    break
                whole.append(x + int(smooth[x:y].argmin()))
            whole.append(i)
        out.append(list(zip(whole, whole[1:])))
    return out


def respoken(x, pitch, a: int, b: int, length: int, want, times: float):
    """The piece [a, b) of steps said ``length`` samples long at the pitch ``want`` (one number for a step of the new place):
    whole periods of the voice are laid at new distances, so the voice stays the same voice."""
    import numpy as np
    first, last = a * HOP, min(len(x), b * HOP)
    marks, at = [], float(first)
    while at < last:
        f = pitch[min(len(pitch) - 1, int(at // HOP))]
        period = RATE / f if f else HOP
        c = int(at)
        if f:  # the mark stands on the strongest place of the period: then the periods lie one upon another
            s, e = max(0, int(c - period / 3)), min(len(x), int(c + period / 3) + 1)
            c = s + int(np.abs(x[s:e]).argmax()) if e > s else c
        if not marks or c - marks[-1][0] > period * 0.4:
            marks.append((c, period, f))
        at = max(at + period * 0.6, c + period)
    out, weight, at = np.zeros(length + 2048), np.zeros(length + 2048), 0.0
    if not marks:
        return out[:length]
    places = np.array([m[0] for m in marks], float)
    while at < length:
        source = first + at / max(1, length) * (last - first)
        c, period, f = marks[int(np.abs(places - source).argmin())]
        goal = want[min(len(want) - 1, int(at // HOP))]
        step = RATE / (goal * times) if f and goal else (RATE / (f * times) if f else HOP)
        half = int(min(period, 900))
        s, e = max(0, c - half), min(len(x), c + half)
        win = 0.5 + 0.5 * np.cos(np.pi * (np.arange(s, e) - c) / half)
        o = int(at) - (c - s)
        cut = max(0, -o)
        out[o + cut:o + e - s] += (x[s:e] * win)[cut:]
        weight[o + cut:o + e - s] += win[cut:]
        at += step
    return (out / np.maximum(weight, 0.35))[:length]


def babble(x, seed: int = 1, semitones: float = 0.0, mix: bool = True):
    """→ (the sound, {syllables, phrases})."""
    import numpy as np
    dice, times = random.Random(seed), 2 ** (semitones / 12)
    loud, pitch = measures(x)
    phrases = syllables(loud)
    if not phrases:
        raise ValueError("в записи не слышно речи")
    known = pitch[pitch > 0]
    middle = float(np.median(known)) if len(known) else 0.0
    line = np.interp(np.arange(len(pitch)), np.flatnonzero(pitch), known) if len(known) else np.zeros(len(pitch))
    line = np.convolve(np.pad(line, 4, mode="edge"), np.ones(9) / 9, "valid")
    out, fade = np.zeros(len(x) + RATE), round(0.012 * RATE)
    bag = [s for p in phrases for s in p]
    for phrase in phrases:
        order = shuffled(len(phrase), dice)
        pieces = [phrase[k] for k in order]
        if len(phrase) < 3 and len(bag) > len(phrase):  # nothing to change places in a word or two: others come in
            others = [s for s in bag if s not in phrase]
            pieces = [min(dice.sample(others, min(4, len(others))), key=lambda s: abs((s[1] - s[0]) - (p[1] - p[0]))) for p in phrase]
        if not mix:
            pieces = phrase
        for (a, b), (c, d) in zip(phrase, pieces):
            room, own = (b - a) * HOP, (d - c) * HOP
            length = room if not mix else int(min(own * 1.5, max(own * 0.7, room)))
            want = line[a:b] if middle else [0.0]
            voice = respoken(x, pitch, c, d, room + fade, np.asarray(want), times) if length >= room else np.concatenate([respoken(x, pitch, c, d, length, np.asarray(want), times), np.zeros(room + fade - length)])
            here, there = 10 ** (loud[a:b].max() / 20), 10 ** (loud[c:d].max() / 20)
            voice = voice * min(3.0, here / max(there, 1e-6))
            voice[:fade] *= np.linspace(0, 1, fade)
            end = min(len(voice), max(length, fade) + (fade if length >= room else 0))
            voice[end - fade:end] *= np.linspace(1, 0, fade)
            out[a * HOP:a * HOP + len(voice)] += voice
    out = out[:len(x)]
    top = np.abs(out).max()
    if top > 0.98:
        out *= 0.98 / top
    return out, {"syllables": len(bag), "phrases": len(phrases), "pitch": round(middle * times)}


def write(path: str, x) -> None:
    import numpy as np
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def main(argv: Sequence[str] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--pitch", type=float, default=0.0)
    ap.add_argument("--mix", type=int, default=1)
    a = ap.parse_args(argv)
    try:
        sound, about = babble(read(a.audio), a.seed, a.pitch, bool(a.mix))
        write(a.out, sound)
    except ImportError as exc:
        print(f"ERROR: в этом Python нет библиотеки {exc.name}", flush=True)
        return 2
    except ValueError as exc:
        print(f"ERROR: {exc}", flush=True)
        return 2
    print("SAID " + " ".join(f"{k}={v}" for k, v in about.items()), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
