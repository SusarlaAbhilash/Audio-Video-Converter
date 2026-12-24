"""Generative film score. Original music built from raga-flavoured scales, tanpura drone, plucked
strings, bowed pads, flute and light percussion. No samples, so nothing to license."""
from __future__ import annotations

import numpy as np
from scipy import signal

SR = 48000
STYLE = {  # scale (semitones), root Hz, bpm, layers
    "neutral": ([0, 2, 4, 7, 9], 146.8, 66, dict(pad=.8, pluck=.35, drone=.3)), "tense": ([0, 1, 3, 6, 7, 10], 110.0, 88, dict(pad=.7, pulse=.7, drone=.35, low=.5)),
    "sad": ([0, 2, 3, 5, 7, 8], 130.8, 54, dict(pad=.9, pluck=.5, flute=.55, drone=.25)), "happy": ([0, 2, 4, 7, 9, 11], 174.6, 104, dict(pad=.45, pluck=.8, perc=.5, flute=.3)),
    "romantic": ([0, 2, 4, 5, 7, 9, 10], 155.6, 70, dict(pad=.8, pluck=.6, flute=.55, drone=.2)), "mystery": ([0, 1, 4, 6, 7, 10], 123.5, 60, dict(pad=.8, pluck=.25, drone=.5, low=.35)),
    "action": ([0, 1, 3, 5, 7, 8, 10], 110.0, 132, dict(pad=.4, pulse=.9, perc=1.0, low=.7)), "triumph": ([0, 2, 4, 5, 7, 9, 11], 146.8, 96, dict(pad=1.0, pluck=.4, perc=.7, low=.4, flute=.3)),
    "devotional": ([0, 1, 4, 5, 7, 8, 11], 138.6, 62, dict(pad=.45, pluck=.6, flute=.6, drone=.8, perc=.25))}


def pluck(f, seconds, rng, bright=.5):
    n = int(seconds * SR); p = max(2, int(SR / f)); x = np.zeros(n); x[:p] = signal.lfilter([1 - .45, 0], [1, -.45], rng.uniform(-1, 1, p))
    d = .9965 ** (220 / f * 1.2); a = np.zeros(p + 2); a[0] = 1; a[p] = -d * bright; a[p + 1] = -d * (1 - bright)
    return signal.lfilter([1], a, x) * np.exp(-np.arange(n) / SR * .7)


def bowed(f, n, rng, partials=7):
    t = np.arange(n) / SR; vib = 1 + .0028 * np.sin(2 * np.pi * rng.uniform(4.4, 5.4) * t + rng.uniform(0, 6)) * np.minimum(1, t / 1.2); out = np.zeros((n, 2))
    for c in range(2):
        for det in (-1.0, 1.0):
            ph = 2 * np.pi * np.cumsum(f * (1 + det * rng.uniform(.0012, .0032)) * vib) / SR
            out[:, c] += sum(np.sin(k * ph + rng.uniform(0, 6)) / k ** 1.75 for k in range(1, partials))
    env = np.minimum(1, np.minimum(t / min(1.4, n / SR * .35), (n / SR - t) / min(1.6, n / SR * .4))); return out * np.maximum(0, env)[:, None] ** 1.3 * .13


def flute(f, seconds, rng, slide=0.0):
    n = int(seconds * SR); t = np.arange(n) / SR; g = f * 2 ** (slide / 12 * np.exp(-t * 9)); vib = 1 + .006 * np.sin(2 * np.pi * 5.2 * t) * np.clip((t - .25) * 2, 0, 1); ph = 2 * np.pi * np.cumsum(g * vib) / SR
    env = np.minimum(1, np.minimum(t / .07, (seconds - t) / .16)).clip(0); x = np.sin(ph) + .28 * np.sin(2 * ph) + .08 * np.sin(3 * ph)
    b = signal.sosfilt(signal.butter(2, [f * .9, min(f * 5, 15000)], "bandpass", fs=SR, output="sos"), rng.standard_normal(n)); return (x + b * .10) * env * .16


def drum(kind, rng):
    n = int(SR * (.45 if kind == "ge" else .22)); t = np.arange(n) / SR
    if kind == "ge":
        return np.sin(2 * np.pi * np.cumsum(62 + 46 * np.exp(-t * 14)) / SR) * np.exp(-t * 9) * .7
    return (np.sin(2 * np.pi * 330 * t) * .5 + np.sin(2 * np.pi * 512 * t) * .3) * np.exp(-t * 26) * .4 + rng.standard_normal(n) * np.exp(-t * 160) * .18


def compose(mood: str, seconds: float, seed: int) -> np.ndarray:
    """Stereo cue that starts, develops and resolves exactly within the requested length."""
    n = int(seconds * SR); out = np.zeros((n + SR * 5, 2))
    if mood not in STYLE or seconds < 1:
        return np.zeros((n, 2))
    scale, root, bpm, mix = STYLE[mood]; rng = np.random.default_rng(seed); beat = 60 / bpm; bar = beat * 4

    def put(x, at, gain, pan=0.0):
        s = int(at * SR); 
        if s >= len(out) or s < 0:
            return
        if x.ndim == 1:
            a = (pan + 1) * np.pi / 4; x = np.column_stack([x * np.cos(a), x * np.sin(a)]) * 1.2
        m = min(len(x), len(out) - s); out[s:s + m] += x[:m] * gain
    note = lambda d: root * 2 ** ((scale[d % len(scale)] + 12 * (d // len(scale))) / 12)
    bars = int(np.ceil(seconds / bar)); prog = [0, rng.integers(2, len(scale)), rng.integers(1, len(scale)), rng.integers(2, len(scale))]
    shape = lambda t: .45 + .55 * np.sin(np.pi * min(1, (t / seconds) ** .8 * .92 + .04))
    for b in range(bars):
        at = b * bar; k = shape(at); deg = 0 if b >= bars - 1 else prog[(b // 1) % 4]; L = min(bar * 1.5, seconds - at + 1.5); m = int(max(.6, L) * SR)
        if mix.get("pad"):
            for d, g in ((deg, .9), (deg + 2, .65), (deg + 4, .55)):
                put(bowed(note(d), m, rng), at, mix["pad"] * g * k)
        if mix.get("low"):
            put(bowed(root / 2 * 2 ** (scale[deg % len(scale)] / 12), m, rng, 5), at, mix["low"] * k)
        if mix.get("drone"):
            for q, d in enumerate((1.5, 2, 2, 1)):
                put(pluck(root * d / 2 * (1 if d != 1 else 1), 3.2, rng, .52), at + q * beat, mix["drone"] * .20 * k, [-.3, .1, .3, 0][q])
        if mix.get("pluck"):
            cur = deg + len(scale)
            for q in range(8):
                if rng.random() < (.62 if q % 2 == 0 else .34):
                    cur = int(np.clip(cur + rng.choice([-2, -1, -1, 1, 1, 2]), 2, 2 * len(scale) + 1)); put(pluck(note(cur), 2.2, rng, .5), at + q * beat / 2 + rng.normal(0, .006), mix["pluck"] * .30 * k, rng.uniform(-.5, .5))
        if mix.get("flute") and b % 2 == 1:
            tt = at; cur = deg + len(scale) + 2
            while tt < at + bar * .85:
                d = float(rng.choice([1, 1, 1.5, 2])) * beat; cur = int(np.clip(cur + rng.choice([-1, -1, 1, 1, 2, -2]), len(scale), 3 * len(scale) - 1)); put(flute(note(cur), d * .96, rng, rng.choice([0, 0, -1, 1])), tt, mix["flute"] * k, .15); tt += d
        if mix.get("pulse"):
            for q in range(8):
                put(pluck(root / (2 if q % 4 == 0 else 1), .35, rng, .56), at + q * beat / 2, mix["pulse"] * (.34 if q % 2 == 0 else .2) * k, (-1) ** q * .25)
        if mix.get("perc"):
            pat = "g.nngn.n" if mood != "action" else "gngngnnn"
            for q, c in enumerate(pat):
                if c != ".":
                    put(drum("ge" if c == "g" else "na", rng), at + q * beat / 2 + rng.normal(0, .004), mix["perc"] * (.55 if q % 4 else .75) * k, .12 if c == "n" else -.08)
    ir = reverb_ir(2.4, .55, seed); wet = np.column_stack([signal.fftconvolve(out[:, c], ir[:, c])[:len(out)] for c in range(2)]); out = (out * .8 + wet * .32)[:n]
    f = np.ones(n); a, z = min(n // 4, int(SR * 1.0)), min(n // 3, int(SR * 2.4)); f[:a] = np.sin(np.linspace(0, np.pi / 2, a)); f[-z:] *= np.cos(np.linspace(0, np.pi / 2, z)); out *= f[:, None]
    return out / max(1e-6, np.abs(out).max()) * .5


def reverb_ir(seconds, damp, seed, ch=2):
    rng = np.random.default_rng(seed + 99); n = int(seconds * SR); t = np.arange(n) / SR; x = rng.standard_normal((n, ch)) * np.exp(-6.9 * t / seconds)[:, None]
    dark = signal.sosfilt(signal.butter(1, 6500 * (1 - damp) + 900, fs=SR, output="sos"), x, axis=0); k = np.minimum(1, t / seconds * 2)[:, None]; x = x * (1 - k) + dark * k; x[:int(SR * .012)] *= .2
    return x / np.sqrt((x ** 2).sum(0))
