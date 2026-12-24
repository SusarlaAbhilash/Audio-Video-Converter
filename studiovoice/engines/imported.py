"""Shots filmed elsewhere: a clip from Gemini, another AI tool or a phone takes the place of a rendered shot.

The clip can keep its own sound (then the people in it speak for themselves and the recorded lines
are left out) or play silently under StudioVoice's voices.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import signal

from ..master import media as MD
from ..master import profile as P

VERSION = 1
MAX_SECONDS, MIN_SECONDS, MAX_SLOW = 60.0, .5, 1.5
SPEECH_LUFS, SOUND_LUFS = -23.0, -30.0                       # where the built-in voices and effects sit before mastering


class ClipError(ValueError):
    """The clip cannot be used; the message tells the owner what to change."""


def own_lines(shot: dict) -> list[dict]:
    """Lines spoken inside the clip. Narration and unseen voices are still recorded by StudioVoice."""
    if (shot.get("clip") or {}).get("sound") != "clip":
        return []
    return [d for d in shot["dialogue"] if d.get("extension") not in ("V.O.", "O.S.") and d["speaker"] != "NARRATOR"]


def spoken(shot: dict) -> dict[str, dict]:
    """When each of the clip's own lines is said: the speaking part, shared out by length of text."""
    lines = own_lines(shot)
    if not lines:
        return {}
    a, b = shot["clip"]["say"]; size = [max(1, len(d["text"])) for d in lines]; out, t = {}, a
    for d, n in zip(lines, size):
        s = (b - a) * n / sum(size); out[d["id"]] = {"at": round(t, 3), "seconds": round(s, 3)}; t += s
    return out


def _pcm(path, rate: int, channels: int, start=0.0, seconds=MAX_SECONDS + 1) -> np.ndarray:
    import subprocess
    r = subprocess.run([*MD.FF, "-ss", f"{start:.4f}", "-i", str(path), "-t", f"{seconds:.4f}", "-map", "0:a:0", "-ac", str(channels), "-ar", str(rate), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if r.returncode:
        raise ClipError("The sound in this clip could not be read. Choose StudioVoice voices for this shot, or export the clip again.")
    return np.frombuffer(r.stdout, np.float32).reshape(-1, channels).copy()


def find_speech(path, seconds: float) -> list[float]:
    """First and last moment that stands clearly above the background. A guess the owner can correct."""
    whole = [min(.2, seconds / 10), round(seconds - min(.2, seconds / 10), 2)]; x = _pcm(path, 16000, 1)[:, 0]
    if len(x) < 8000:
        return whole
    x = signal.sosfiltfilt(signal.butter(4, (250, 3400), "bandpass", fs=16000, output="sos"), x); n = len(x) // 800; db = 10 * np.log10(np.maximum((x[: n * 800].reshape(n, 800) ** 2).mean(1), 1e-10)); db = np.convolve(np.pad(db, 1, mode="edge"), np.ones(3) / 3, "valid")
    low, high = np.percentile(db, 15), np.percentile(db, 97)
    if high - low < 6 or high < -60:
        return whole
    on = np.flatnonzero(np.diff(np.concatenate([[0], (db > low + .45 * (high - low)).astype(int), [0]]))).reshape(-1, 2); on = on[on[:, 1] - on[:, 0] >= 3]
    if not len(on):
        return whole
    return [round(max(0.0, on[0, 0] * .05 - .1), 2), round(min(seconds, on[-1, 1] * .05 + .1), 2)]


def describe(path: Path, media: dict) -> dict:
    """Read a video once, when it is attached to a shot."""
    try:
        i = MD.probe(path)
    except MD.MediaError:
        raise ClipError(f"“{media['name']}” could not be read. Export it again as MP4.") from None
    v = next((s for s in i["streams"] if s["codec_type"] == "video"), None); sound = any(s["codec_type"] == "audio" for s in i["streams"])
    if not v:
        raise ClipError(f"“{media['name']}” has no picture.")
    secs = float(v.get("duration") or i["format"].get("duration") or 0); a, b = map(int, v["avg_frame_rate"].split("/"))
    if secs > MAX_SECONDS + .5:
        raise ClipError(f"“{media['name']}” is {secs:.0f} seconds long. One shot can use up to {MAX_SECONDS:.0f} seconds, so cut the clip into parts first.")
    if secs < MIN_SECONDS:
        raise ClipError(f"“{media['name']}” is shorter than half a second.")
    secs = round(min(secs, MAX_SECONDS), 3); turned = any(abs(int(x.get("rotation", 0))) % 180 == 90 for x in v.get("side_data_list", [])); w, h = (v["height"], v["width"]) if turned else (v["width"], v["height"])
    return {"media": media["id"], "key": media["key"], "name": media["name"], "seconds": secs, "width": w, "height": h, "fps": round(a / b, 3) if b else 24.0, "has_sound": sound, "sound": "clip" if sound else "voices", "fit": "fill", "gain": 0.0, "say": find_speech(path, secs) if sound else [0.0, secs]}


def _colour(path) -> str:
    """Name the source matrix when the file does not, so nothing shifts on the way to BT.709."""
    v = next(s for s in MD.probe(path)["streams"] if s["codec_type"] == "video"); known = v.get("color_space") not in (None, "unknown", "reserved")
    return "scale=out_color_matrix=bt709:out_range=tv" + ("" if known else f":in_color_matrix={'bt709' if v['height'] >= 720 else 'bt601'}")


def film(path, clip: dict, width: int, height: int, fps: int, frames: int, out: Path, cancelled=None) -> float:
    """The shot as an exact-length intermediate. Returns how much it had to be slowed down."""
    have, need = clip["seconds"], frames / fps; slow = need / have if need > have + 1.5 / fps else 1.0
    if slow > MAX_SLOW or (slow > 1.02 and clip["sound"] == "clip"):
        raise ClipError(f"The clip “{clip['name']}” is {have:.1f} s long, but its shot needs {need:.1f} s for the recorded lines. Import a longer clip{'' if clip['sound'] == 'clip' or not clip['has_sound'] else ', use the clip’s own sound,'} or move a line to another shot.")
    src = clip["fps"] / slow; vf = [f"setpts=(PTS-STARTPTS)*{slow:.6f}", _colour(path)]
    vf += [f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1", *MD.conform(width, height, fps, clip["fit"], fps)] if slow > 1.02 else MD.conform(width, height, fps, clip["fit"], src)
    MD.run([*MD.FF, "-i", path, "-map", "0:v:0", "-an", "-vf", ",".join([*vf, "tpad=stop_mode=clone:stop_duration=1", f"trim=end_frame={frames}", "format=yuv420p10le"]), "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", out], cancelled=cancelled)
    return round(slow, 3)


def sound(path, clip: dict, start: float, seconds: float, speaking: bool) -> np.ndarray:
    """The clip's own sound from `start`, stereo, level-matched to the built-in voices or effects."""
    from ..audio import mix as M
    x = _pcm(path, M.SR, 2, start, seconds); a, b = clip["say"]; part = x[int(max(0, a - start) * M.SR):int(max(0, b - start) * M.SR)] if speaking else x; part = part if len(part) > M.SR * .4 else x
    level = M.loudness(M.blocks(part)) if len(part) else -70; gain = float(np.clip((SPEECH_LUFS if speaking else SOUND_LUFS) - level, -18, 18)) if level > -65 else 0.0
    return x * np.float32(10 ** ((gain + clip["gain"]) / 20))


def picture(path, clip: dict, at: float, width: int, height: int, out: Path):
    """One frame, `at` from 0 (start) to 1 (end)."""
    MD.run([*MD.FF, "-ss", f"{max(0, min(clip['seconds'] - .1, at * clip['seconds'])):.3f}", "-i", path, "-map", "0:v:0", "-frames:v", "1", "-vf", ",".join(MD.conform(width, height, 24, clip["fit"], 24)), *(["-q:v", "2"] if out.suffix == ".jpg" else []), out])


def shape(aspect: str, height: int) -> tuple[int, int]:
    return P.even(height * P.ASPECTS[aspect][1]), height
