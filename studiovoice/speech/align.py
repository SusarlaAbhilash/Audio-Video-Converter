"""Phoneme-accurate lip-sync for any voice, language or recording.

eSpeak speaks the same text and tells us exactly when each phoneme occurs. Dynamic time warping
over MFCCs then maps that reference timeline onto the real performance, so visemes land on the
sounds actually spoken, not on letters or loudness.
"""
from __future__ import annotations

import numpy as np

from . import espeak

LANG = {"en": "en-us", "te": "te", "hi": "hi", "ta": "ta", "kn": "kn", "ml": "ml", "bn": "bn", "gu": "gu", "mr": "mr", "pa": "pa", "od": "or", "or": "or", "ur": "ur", "as": "as", "ne": "ne", "kok": "kok", "sa": "hi", "mai": "hi", "doi": "hi", "brx": "hi", "sd": "sd"}

VISEME = {}
for v, chars in {"PP": "pbmɓ", "FF": "fvʋ", "TH": "θð", "DD": "tdʈɖɗ", "KK": "kɡgŋqxɣhɦ", "CH": "ʃʒtʃdʒɕʑ", "SS": "szʂʐ", "NN": "nɳɲlɭɫ", "RR": "rɹɾɽɻ",
                 "AA": "aɑæɐʌɒɜ", "EE": "eɛəɚɝ", "II": "iɪjyɨ", "OO": "oɔɵ", "UU": "uʊwɯ"}.items():
    for c in chars:
        VISEME.setdefault(c, v)
VISEME.update({"t͡ʃ": "CH", "d͡ʒ": "CH", "tʃ": "CH", "dʒ": "CH", "c": "CH", "ɟ": "CH"})


def viseme(ph: str) -> str | None:
    p = ph.strip("ˈˌː ̪'")
    if not p or p in ("_", "_:", "|"):
        return "REST"
    if p[:2] in VISEME:
        return VISEME[p[:2]]
    return next((VISEME[c] for c in p if c in VISEME), None)


def mfcc(x: np.ndarray, sr: int, hop=.010, win=.025, n=13) -> np.ndarray:
    from scipy.fft import dct
    x = np.append(x[0], x[1:] - .97 * x[:-1]) if len(x) > 1 else x
    h, w = int(sr * hop), int(sr * win); nfft = 1 << int(np.ceil(np.log2(w)))
    x = np.pad(x, (w // 2, w)); frames = np.lib.stride_tricks.sliding_window_view(x, w)[::h]
    p = np.abs(np.fft.rfft(frames * np.hamming(w), nfft)) ** 2
    mel = lambda f: 2595 * np.log10(1 + f / 700); inv = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = np.floor((nfft + 1) * inv(np.linspace(mel(60), mel(7600), 28)) / sr).astype(int); fb = np.zeros((26, p.shape[1]))
    for i in range(26):
        a, b, c = pts[i:i + 3]; b = max(b, a + 1); c = max(c, b + 1)
        fb[i, a:b] = np.linspace(0, 1, b - a, endpoint=False); fb[i, b:c] = np.linspace(1, 0, c - b, endpoint=False)
    m = dct(np.log(p @ fb.T + 1e-8), axis=1, norm="ortho")[:, :n]
    return (m - m.mean(0)) / (m.std(0) + 1e-6)


def dtw(a: np.ndarray, b: np.ndarray, band=.30) -> np.ndarray:
    """For every frame of a, the matching frame of b (monotonic)."""
    n, m = len(a), len(b)
    cost = np.sqrt(np.maximum(0, (a ** 2).sum(1)[:, None] + (b ** 2).sum(1)[None] - 2 * a @ b.T))
    i = np.arange(n)[:, None] / max(1, n - 1); j = np.arange(m)[None] / max(1, m - 1); cost[np.abs(i - j) > band] = 1e6
    D = np.full((n + 1, m + 1), np.inf); D[0, 0] = 0
    for d in range(2, n + m + 1):                           # anti-diagonals keep this vectorised
        x = np.arange(max(1, d - m), min(n, d - 1) + 1); y = d - x
        D[x, y] = cost[x - 1, y - 1] + np.minimum(np.minimum(D[x - 1, y] + .2, D[x, y - 1] + .2), D[x - 1, y - 1])
    x, y = n, m; match = np.zeros(n); cnt = np.zeros(n)
    while x > 0 and y > 0:
        match[x - 1] += y - 1; cnt[x - 1] += 1
        k = int(np.argmin((D[x - 1, y - 1], D[x - 1, y], D[x, y - 1])))
        x, y = (x - 1, y - 1) if k == 0 else (x - 1, y) if k == 1 else (x, y - 1)
    return np.maximum.accumulate(match / np.maximum(cnt, 1))


def trim(x, sr, floor=.012):
    e = np.convolve(np.abs(x), np.ones(int(sr * .02)) / int(sr * .02), "same"); i = np.nonzero(e > floor * max(.2, e.max() * 4))[0]
    return (0, len(x)) if len(i) == 0 else (max(0, i[0] - int(sr * .02)), min(len(x), i[-1] + int(sr * .04)))


def visemes(audio: np.ndarray, sr: int, text: str, lang: str) -> list[list]:
    """[[start, end, viseme, strength], ...] in seconds of the given audio."""
    ref, rsr, ph = espeak.synth(text, LANG.get(lang, "en-us"), rate=170)
    if not ph:
        return []
    a0, a1 = trim(audio, sr); r0, r1 = trim(ref, rsr)
    A, R = mfcc(audio[a0:a1], sr), mfcc(ref[r0:r1], rsr)
    match = dtw(R, A) * .010 + a0 / sr
    to = lambda t: float(np.interp((t - r0 / rsr) / .010, np.arange(len(match)), match))
    env = np.convolve(np.abs(audio), np.ones(int(sr * .03)) / int(sr * .03), "same"); peak = np.percentile(env, 97) + 1e-6
    times = [t for t, _ in ph] + [len(ref) / rsr]; out = []
    for (t, p), nxt in zip(ph, times[1:]):
        v = viseme(p)
        if v in (None, "REST"):
            continue
        s, e = to(t), max(to(nxt), to(t) + .035)
        loud = float(env[int(np.clip(s * sr, 0, len(env) - 1)):int(np.clip(e * sr, 1, len(env))) or None].max(initial=0) / peak)
        k = 1.0 if v in ("PP", "FF") else float(np.clip(.45 + .75 * loud, .35, 1.15))
        if out and out[-1][2] == v and s - out[-1][1] < .03:
            out[-1][1] = round(e, 3); continue
        out.append([round(s, 3), round(e, 3), v, round(k, 2)])
    return out
