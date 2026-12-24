"""5.1 mixing: dialogue, music and effects stems, positioning, room, ducking and BS.1770 loudness.

Channel order everywhere is WAVE/FFmpeg 5.1: L R C LFE Ls Rs.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from .score import reverb_ir

SR = 48000
L, R, C, LFE, LS, RS = range(6)
SPEAKERS = {L: -30, C: 0, R: 30, RS: 110, LS: -110}
ROOMS = {"room": (.45, .10), "kitchen": (.5, .13), "office": (.55, .11), "hospital": (.8, .15), "cafe": (.6, .11), "none": (.3, .04), "temple": (2.3, .20), "city": (.9, .05), "city_far": (.5, .03), "village": (.4, .025), "forest": (.9, .05), "park": (.5, .03), "sea": (.4, .02)}
TARGETS = {"streaming": (-14.0, -1.0, "programme"), "broadcast_eu": (-23.0, -1.0, "programme"), "broadcast_us": (-24.0, -2.0, "programme"), "cinema_streaming": (-27.0, -2.0, "dialogue")}
TARGET_LABELS = {"streaming": "Web & social · −14 LUFS", "broadcast_eu": "Broadcast EBU R128 · −23 LUFS", "broadcast_us": "Broadcast ATSC A/85 · −24 LKFS", "cinema_streaming": "Premium streaming · −27 LKFS dialogue-gated"}


def pan_gains(az: float) -> np.ndarray:
    """Constant-power pairwise panning over the five main speakers; azimuth in degrees, right positive."""
    az = (az + 180) % 360 - 180; g = np.zeros(6); ring = sorted(SPEAKERS.items(), key=lambda s: s[1]); ang = [a for _, a in ring]
    for i in range(5):
        a, b = ang[i], ang[(i + 1) % 5] + (360 if i == 4 else 0); z = az if az >= a else az + 360
        if a <= z <= b:
            t = (z - a) / (b - a) * np.pi / 2; g[ring[i][0]], g[ring[(i + 1) % 5][0]] = np.cos(t), np.sin(t); break
    return g


def place(bus: np.ndarray, x: np.ndarray, at: float, gain_db=0.0, az=0.0, az_to=None, lfe=0.0):
    s = int(round(at * SR)); m = min(len(x), len(bus) - s)
    if m <= 0 or s < 0:
        return
    x = np.asarray(x[:m], np.float32) * 10 ** (gain_db / 20)
    if x.ndim == 2:                                         # stereo beds keep their image
        bus[s:s + m, L] += x[:, 0]; bus[s:s + m, R] += x[:, 1]
    elif az_to is None or az_to == az:
        bus[s:s + m] += x[:, None] * pan_gains(az).astype(np.float32)
    else:
        k = max(2, m // 1200); path = np.stack([pan_gains(a) for a in np.linspace(az, az_to, k)]); t = np.linspace(0, k - 1, m); i = np.minimum(t.astype(int), k - 2); u = (t - i)[:, None]
        bus[s:s + m] += x[:, None] * (path[i] * (1 - u) + path[i + 1] * u).astype(np.float32)
    if lfe:
        mono = x if x.ndim == 1 else x.mean(1); bus[s:s + m, LFE] += signal.sosfilt(signal.butter(4, 110, fs=SR, output="sos"), mono).astype(np.float32) * 10 ** (lfe / 20)


def resample(x, sr):
    if sr == SR:
        return x.astype(np.float32)
    g = np.gcd(int(sr), SR); return signal.resample_poly(x, SR // g, int(sr) // g, axis=0).astype(np.float32)


def room_sound(bus: np.ndarray, kind: str, seed=0) -> np.ndarray:
    """Put dialogue into the location: early body in front, diffuse tail in the surrounds."""
    t, wet = ROOMS.get(kind, ROOMS["room"]); src = bus[:, [L, R, C]].sum(1)
    if not np.any(src):
        return bus
    ir = reverb_ir(t, .5, seed, 4); out = bus.copy()
    for c, k in ((L, 0), (R, 1), (LS, 2), (RS, 3)):
        out[:, c] += signal.fftconvolve(src, ir[:, k])[:len(bus)].astype(np.float32) * wet
    return out


def envelope(x, attack=.02, release=.35):
    m = np.abs(x[:, [L, R, C]]).max(1); hop = 240; p = m[: len(m) // hop * hop].reshape(-1, hop).max(1) if len(m) >= hop else np.array([m.max(initial=0)])
    a, r = np.exp(-hop / SR / attack), np.exp(-hop / SR / release); e = np.zeros(len(p)); y = 0.0
    for i, v in enumerate(p):
        y = v + (y - v) * (a if v > y else r); e[i] = y
    return np.interp(np.arange(len(m)), np.arange(len(e)) * hop, e)


def duck(music: np.ndarray, dialogue: np.ndarray, depth_db=9.0) -> np.ndarray:
    k = np.clip(envelope(dialogue) / .06, 0, 1); return music * (10 ** (-depth_db * k / 20)).astype(np.float32)[:, None]


_K = None


def k_weight(x):
    global _K
    if _K is None:                                          # ITU-R BS.1770 filters at 48 kHz
        _K = np.array([[1.53512485958697, -2.69169618940638, 1.19839281085285, 1, -1.69065929318241, .73248077421585], [1, -2, 1, 1, -1.99004745483398, .99007225036621]])
    return signal.sosfilt(_K, x, axis=0)


def blocks(x: np.ndarray) -> np.ndarray:
    """Channel-weighted mean square of 400 ms blocks, 75 % overlap. Supports (n,2) and (n,6)."""
    w = np.array([1, 1, 1, 0, 1.41, 1.41]) if x.shape[1] == 6 else np.ones(x.shape[1]); hop = SR // 10
    if len(x) < hop * 4:
        x = np.vstack([x, np.zeros((hop * 4 - len(x), x.shape[1]), x.dtype)])
    p = (k_weight(x) ** 2 @ w); p = p[: len(p) // hop * hop].reshape(-1, hop).mean(1); return np.convolve(p, np.ones(4) / 4, "valid")


def loudness(ms: np.ndarray) -> float:
    lk = -.691 + 10 * np.log10(np.maximum(ms, 1e-12)); a = ms[lk > -70]
    if not len(a):
        return -70.0
    rel = -.691 + 10 * np.log10(a.mean()) - 10; g = a[-.691 + 10 * np.log10(a) > rel]; return float(-.691 + 10 * np.log10(g.mean()))


def dialogue_blocks(ms: np.ndarray, spans: list[tuple[float, float]]) -> np.ndarray:
    keep = np.zeros(len(ms), bool)
    for a, b in spans:
        keep[max(0, int(a * 10)):max(0, int(b * 10) - 2)] = True
    return ms[keep]


def true_peak(x: np.ndarray) -> float:
    m = 1e-9
    for i in range(0, len(x), SR * 10):
        m = max(m, float(np.abs(signal.resample_poly(x[max(0, i - 64): i + SR * 10 + 64], 4, 1, axis=0)).max()))
    return 20 * np.log10(m)


def limit(x: np.ndarray, ceiling_db: float) -> np.ndarray:
    """Look-ahead limiter on the 4x oversampled peak, linked across channels."""
    c = 10 ** ((ceiling_db - .15) / 20); hop = 48; n = int(np.ceil(len(x) / hop)); pk = np.zeros(n)
    for i in range(0, n, 10000):
        seg = x[max(0, i * hop - 48):(i + 10000) * hop + 48]; up = np.abs(signal.resample_poly(seg, 4, 1, axis=0)).max(1); off = (min(48, i * hop)) * 4; up = up[off: off + min(10000, n - i) * hop * 4]
        up = np.pad(up, (0, max(0, min(10000, n - i) * hop * 4 - len(up)))); pk[i:i + 10000] = up.reshape(-1, hop * 4).max(1)
    g = np.minimum(1, c / np.maximum(pk, 1e-9))
    if g.min() >= 1:
        return x
    from scipy.ndimage import minimum_filter1d
    g = minimum_filter1d(g, 11); r = np.exp(-1 / 80); y = 1.0
    for i in range(n):
        y = g[i] if g[i] < y else min(g[i], 1 - (1 - y) * r); g[i] = y
    g = np.convolve(np.pad(g, 5, mode="edge"), np.hanning(13)[1:-1] / np.hanning(13)[1:-1].sum(), "valid"); g = np.minimum(g, 1)
    return x * np.interp(np.arange(len(x)), np.arange(n) * hop + hop / 2, g).astype(np.float32)[:, None]


def downmix(x: np.ndarray) -> np.ndarray:
    """Lo/Ro fold-down (ITU-R BS.775)."""
    k = np.float32(.7071); return np.column_stack([x[:, L] + k * x[:, C] + k * x[:, LS], x[:, R] + k * x[:, C] + k * x[:, RS]])
