"""Original, licence-free ambience and Foley, synthesised from physical-ish models.

Every generator is deterministic for a seed. Ambiences return (n, 4) = L, R, Ls, Rs with
decorrelated channels, so the surround bed is genuinely multichannel rather than an upmix.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

SR = 48000


def _bp(x, lo, hi, order=2):
    lo, hi = max(15, lo), min(SR / 2 - 200, hi)
    return signal.sosfilt(signal.butter(order, [lo, hi], "bandpass", fs=SR, output="sos"), x, axis=0)


def _lp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, "lowpass", fs=SR, output="sos"), x, axis=0)


def _hp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, "highpass", fs=SR, output="sos"), x, axis=0)


def pink(rng, shape):
    b, a = [0.049922035, -0.095993537, 0.050612699, -0.004408786], [1, -2.494956002, 2.017265875, -0.522189400]
    return signal.lfilter(b, a, rng.standard_normal(shape), axis=0) * 6


def lfo(rng, n, f, ch=4, depth=1.0):
    k = max(4, int(n / SR * f) + 4)
    pts = rng.uniform(1 - depth, 1, (k, ch)); t = np.linspace(0, k - 1, n); i = np.minimum(t.astype(int), k - 2); u = (t - i)[:, None]; u = u * u * (3 - 2 * u)
    return pts[i] * (1 - u) + pts[i + 1] * u


def scatter(rng, n, rate, make, spread=1.0):
    """Drop short mono events around the listener."""
    out = np.zeros((n, 4))
    for _ in range(rng.poisson(rate * n / SR)):
        e = make(rng); s = rng.integers(0, max(1, n)); m = min(len(e), n - s); a = rng.uniform(-np.pi, np.pi)
        g = np.maximum(0, np.cos(a - np.array([-.6, .6, -2.2, 2.2]))) ** 1.2 * spread * rng.uniform(.3, 1)
        out[s:s + m] += e[:m, None] * g
    return out


def rain(rng, n):
    bed = _bp(pink(rng, (n, 4)), 500, 9000) * .30 * lfo(rng, n, .2, depth=.3) + _lp(rng.standard_normal((n, 4)), 300) * .20

    def drop(r):
        L = int(SR * r.uniform(.004, .02)); t = np.arange(L) / SR; return np.sin(2 * np.pi * r.uniform(1800, 5200) * t * (1 + 6 * t)) * np.exp(-t * r.uniform(250, 700)) * .5
    return bed + scatter(rng, n, 70, drop) * .5


def wind(rng, n, amount=1.0):
    x = pink(rng, (n, 4)); return (_bp(x, 120, 520) * lfo(rng, n, .25, depth=.8) + _bp(x, 500, 1400) * .25 * lfo(rng, n, .4, depth=.95) ** 2) * .55 * amount


def birds(rng, n, rate=.8):
    def chirp(r):
        parts = []
        f0 = r.uniform(2300, 5200)
        for _ in range(r.integers(1, 6)):
            L = int(SR * r.uniform(.04, .13)); t = np.linspace(0, 1, L); f = f0 * (1 + r.uniform(-.25, .3) * t + .04 * np.sin(2 * np.pi * r.uniform(3, 9) * t))
            parts += [np.sin(2 * np.pi * np.cumsum(f) / SR) * np.sin(np.pi * t) ** 1.5, np.zeros(int(SR * r.uniform(.03, .12)))]
        return np.concatenate(parts) * .22
    return scatter(rng, n, rate, chirp)


def crickets(rng, n):
    t = np.arange(n) / SR; out = np.zeros((n, 4))
    for c in range(4):
        for _ in range(3):
            f, r = rng.uniform(3900, 5200), rng.uniform(14, 24); gate = (np.sin(2 * np.pi * rng.uniform(.5, 1.1) * t + rng.uniform(0, 6)) > -.2)
            out[:, c] += np.sin(2 * np.pi * f * t) * np.maximum(0, np.sin(2 * np.pi * r * t + rng.uniform(0, 6))) ** 3 * _lp(gate.astype(float), 30) * .035
    return out


def traffic(rng, n, far=False):
    bed = _lp(pink(rng, (n, 4)), 260 if far else 420) * .55 * lfo(rng, n, .12, depth=.5)

    def passing(r):
        L = int(SR * r.uniform(3.5, 6)); t = np.linspace(-1, 1, L); env = np.exp(-(t * 2.6) ** 2); x = _bp(pink(r, L), 90, r.uniform(700, 1500))
        eng = sum(np.sin(2 * np.pi * np.cumsum(r.uniform(55, 85) * k * (1 - .05 * np.tanh(t * 3))) / SR) / k for k in (1, 2, 3)); return (x * .8 + eng * .10) * env

    def horn(r):
        L = int(SR * r.uniform(.12, .5)); t = np.arange(L) / SR; f = r.uniform(380, 520); return np.tanh(2 * (np.sin(2 * np.pi * f * t) + np.sin(2 * np.pi * f * 1.26 * t))) * np.minimum(1, np.minimum(t, t[::-1]) * 60) * .09
    return bed + scatter(rng, n, .05 if far else .22, passing) * (.3 if far else .8) + scatter(rng, n, .05 if far else .14, horn) * (.25 if far else .55)


def sea(rng, n):
    t = np.arange(n) / SR; out = _lp(pink(rng, (n, 4)), 400) * .3
    for c in range(4):
        w = np.maximum(0, np.sin(2 * np.pi * t / rng.uniform(6.5, 8.5) + rng.uniform(0, .8) + c * .25)) ** 2.4; out[:, c] += _bp(pink(rng, n), 250, 6500) * w * .55
    return out


def walla(rng, n):
    """Unintelligible crowd murmur from formant-filtered glottal noise."""
    out = np.zeros((n, 4))
    for _ in range(12):
        f0 = rng.uniform(95, 230) * (1 + .06 * lfo(rng, n, 1.6, 1)[:, 0]); src = signal.sawtooth(2 * np.pi * np.cumsum(f0) / SR); v = np.zeros(n)
        for lo, hi in ((300, 800), (900, 1900), (2200, 3000)):
            v += _bp(src, lo, hi, 1) * lfo(rng, n, rng.uniform(3, 6), 1, .95)[:, 0] ** 2
        a = rng.uniform(-np.pi, np.pi); out += v[:, None] * lfo(rng, n, .6, 1, 1)[:, :1] * np.maximum(.1, np.cos(a - np.array([-.6, .6, -2.2, 2.2]))) * .022
    return _lp(out, 2600)


def room(rng, n):
    t = np.arange(n) / SR; return _lp(pink(rng, (n, 4)), 240) * .10 + _bp(rng.standard_normal((n, 4)), 1500, 6000) * .0025 + (np.sin(2 * np.pi * 50 * t) * .002)[:, None]


def fire(rng, n):
    crack = lambda r: _hp(r.standard_normal(int(SR * .02)), 1200) * np.exp(-np.arange(int(SR * .02)) / SR * 260) * r.uniform(.2, 1); return _bp(pink(rng, (n, 4)), 60, 500) * .5 * lfo(rng, n, 2, depth=.5) + scatter(rng, n, 9, crack) * .5


def bells(rng, n):
    def bell(r):
        L = SR * 4; t = np.arange(L) / SR; f = r.choice([420, 560, 700]); return sum(np.sin(2 * np.pi * f * k * t) * np.exp(-t * d) * a for k, d, a in ((1, .9, 1), (2.0, 1.3, .6), (2.76, 1.9, .5), (5.4, 3.2, .25))) * .08
    return scatter(rng, n, .16, bell)


def beep(rng, n):
    out = np.zeros((n, 4)); t = np.arange(int(SR * .09)) / SR; b = np.sin(2 * np.pi * 980 * t) * np.sin(np.pi * t / t[-1]) * .05
    for s in range(int(SR * .4), n - len(b), int(SR * 1.05)):
        out[s:s + len(b), 1] += b; out[s:s + len(b), 0] += b * .4
    return out


def ambience(kind: str, time: str, weather: str, seconds: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed); n = int(seconds * SR); night = time in ("NIGHT", "EVENING"); calls = {
        "none": lambda: np.zeros((n, 4)), "room": lambda: room(rng, n), "kitchen": lambda: room(rng, n) * 1.4, "office": lambda: room(rng, n) * 1.5 + walla(rng, n) * .22, "hospital": lambda: room(rng, n) * 1.4 + beep(rng, n) + walla(rng, n) * .12,
        "cafe": lambda: room(rng, n) + walla(rng, n) * 1.3, "city": lambda: traffic(rng, n) + (crickets(rng, n) * .3 if night else walla(rng, n) * .5), "city_far": lambda: traffic(rng, n, True) + wind(rng, n, .5) + (crickets(rng, n) * .5 if night else 0),
        "village": lambda: wind(rng, n, .35) + (crickets(rng, n) if night else birds(rng, n, 1.0)), "forest": lambda: wind(rng, n, .7) + (crickets(rng, n) * 1.4 if night else birds(rng, n, 1.8)), "park": lambda: wind(rng, n, .4) + (crickets(rng, n) if night else birds(rng, n, 1.2)) + traffic(rng, n, True) * .3,
        "sea": lambda: sea(rng, n) + wind(rng, n, .4), "temple": lambda: wind(rng, n, .25) + bells(rng, n) + (crickets(rng, n) * .5 if night else birds(rng, n, .5))}
    x = calls.get(kind, calls["room"])()
    if kind == "sea" and time == "DAY":
        x = x + birds(rng, n, .2) * .6
    inside = kind in ("room", "kitchen", "office", "hospital", "cafe")
    if weather == "rain":
        x = x + (_lp(rain(rng, n), 900) * .5 if inside else rain(rng, n) * 1.25)
    if weather == "fire":
        x = x + fire(rng, n)
    return x


def footstep(rng, surface="hard", weight=1.0):
    n = int(SR * .22); t = np.arange(n) / SR
    thump = np.sin(2 * np.pi * (95 * np.exp(-t * 18) + 48) * t) * np.exp(-t * 38) * .8 * weight
    lo, hi, dec = {"hard": (900, 5200, 70), "soft": (200, 1300, 45), "earth": (300, 2600, 34), "wet": (700, 7000, 26)}[surface]
    x = thump + _bp(rng.standard_normal(n), lo, hi) * np.exp(-t * dec) * .5
    toe = int(SR * rng.uniform(.06, .09)); x[toe:] += _bp(rng.standard_normal(n - toe), lo * 1.2, hi) * np.exp(-t[:n - toe] * dec * 1.5) * .28
    if surface == "earth":
        x += _bp(rng.standard_normal(n), 1500, 6000) * (rng.random(n) > .97) * np.exp(-t * 20) * 1.2
    return x * rng.uniform(.8, 1.1) * .30


def cloth(rng, seconds=.5):
    n = int(SR * seconds); return _bp(rng.standard_normal(n), 900, 5200) * lfo(rng, n, 9, 1, 1)[:, 0] ** 3 * np.sin(np.pi * np.linspace(0, 1, n)) * .05


def thunder(rng):
    n = SR * 6; t = np.arange(n) / SR; x = _lp(pink(rng, n), 160) * np.exp(-t * .75) * (.4 + lfo(rng, n, 3, 1, .9)[:, 0]) + _bp(rng.standard_normal(n), 200, 2500) * np.exp(-t * 7) * .35; return x * .9


def door(rng):
    n = int(SR * .5); t = np.arange(n) / SR; return np.sin(2 * np.pi * 88 * t) * np.exp(-t * 22) * .7 + _bp(rng.standard_normal(n), 300, 2400) * np.exp(-t * 48) * .6


def whoosh(rng):
    n = int(SR * .9); e = np.sin(np.pi * np.linspace(0, 1, n)) ** 2; return _bp(pink(rng, n), 250, 3800) * e * .45


EFFECTS = {"thunder": ("Thunder", thunder), "door": ("Door close", door), "whoosh": ("Whoosh", whoosh), "footstep": ("Footstep", footstep), "bell": ("Temple bell", lambda r: bells(np.random.default_rng(4), SR * 5)[:, 0] + 0), "fire": ("Fire crackle", lambda r: fire(r, SR * 6)[:, 0]), "rain": ("Rain loop", lambda r: rain(r, SR * 10)[:, 0])}
