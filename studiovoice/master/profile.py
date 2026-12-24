"""Export choices: every selection is validated once and resolved to exact numbers."""
from __future__ import annotations

from ..audio.mix import TARGETS

RESOLUTIONS = {"720p": ("720p HD", None, 720), "1080p": ("1080p Full HD", None, 1080), "2k_dci": ("2K DCI", 2048, 1080), "qhd": ("QHD 1440p", None, 1440), "4k_uhd": ("4K UHD", None, 2160), "4k_dci": ("4K DCI", 4096, 2160)}
ASPECTS = {"16:9": ("Widescreen 16:9", 16 / 9), "1.43": ("Tall large-format 1.43:1", 1.43), "1.90": ("Digital large-format 1.90:1", 1.90), "2.39": ("CinemaScope 2.39:1", 2.39), "9:16": ("Vertical 9:16", 9 / 16), "1:1": ("Square 1:1", 1.0)}
CODECS = {"h264": "H.264 / AVC", "hevc": "H.265 / HEVC"}
AUDIO = {"stereo_aac": ("Stereo AAC", [("aac", 2, 320000)]), "surround_ac3": ("Dolby Digital AC-3 5.1", [("ac3", 6, 640000)]), "dual_ac3": ("AC-3 5.1 + AC-3 stereo", [("ac3", 6, 640000), ("ac3", 2, 224000)]),
         "wav_master": ("Stereo AAC + 24-bit 5.1 WAV master", [("aac", 2, 320000)])}
QUALITY = {"draft": ("Draft", 2 / 3, {"realistic": 8, "2d": 6}), "standard": ("Standard", 1.0, {"realistic": 16, "2d": 8}), "final": ("Final", 1.0, {"realistic": 64, "2d": 16})}
GRADES = {"none": "None", "cinematic": "Cinematic teal & amber", "golden": "Golden hour", "cool": "Cool dusk", "noir": "Noir", "bleach": "Bleach bypass", "vintage": "Vintage print", "vivid": "Vivid"}


def even(x):
    return max(2, int(round(x / 2)) * 2)


def raster(resolution: str, aspect: str) -> tuple[int, int]:
    _, w, h = RESOLUTIONS[resolution]; r = ASPECTS[aspect][1]
    if r < 1:
        return even(h), even(h / r)
    if w:                                                   # DCI tiers fix the width; 1.90 is the exact container
        return (w, h) if aspect == "1.90" else (w, {"2.39": {2048: 858, 4096: 1716}[w]}.get(aspect) or even(w / r))
    return even(h * r), h


def normalize(o: dict) -> dict:
    p = {"resolution": "720p", "fps": 24, "aspects": ["16:9"], "companion": True, "fit": "fit", "codec": "h264", "audio": "stereo_aac", "loudness": "streaming", "quality": "standard", "stems": False, **{k: v for k, v in (o or {}).items() if v is not None}}
    for key, table in (("resolution", RESOLUTIONS), ("codec", CODECS), ("audio", AUDIO), ("loudness", TARGETS), ("quality", QUALITY)):
        if p[key] not in table:
            raise ValueError(f"Unknown {key} “{p[key]}”. Choose one of: {', '.join(table)}.")
    if p["fps"] not in (24, 25, 30, 60):
        raise ValueError("Frame rate must be 24, 25, 30 or 60 FPS.")
    if p["fit"] not in ("fit", "fill"):
        raise ValueError("Aspect handling must be Fit or Fill.")
    a = list(dict.fromkeys(p["aspects"] or []))
    if not a or any(x not in ASPECTS for x in a):
        raise ValueError("Choose at least one screen format: " + ", ".join(ASPECTS) + ".")
    if p["companion"] and "16:9" not in a and any(x in ("1.43", "1.90", "2.39") for x in a):
        a.append("16:9")
    p["aspects"] = a
    p["outputs"] = [{"aspect": x, "width": raster(p["resolution"], x)[0], "height": raster(p["resolution"], x)[1], "label": ASPECTS[x][0]} for x in a]
    p["tracks"] = [{"codec": c, "channels": n, "bitrate": b} for c, n, b in AUDIO[p["audio"]][1]]
    return p


def render_size(profile: dict, output: dict) -> tuple[int, int]:
    s = QUALITY[profile["quality"]][1]; return even(output["width"] * s), even(output["height"] * s)


def samples(profile: dict, look: str) -> int:
    return QUALITY[profile["quality"]][2]["2d" if look == "2d" else "realistic"]


def grade_filter(name: str, adjust: dict | None = None) -> list[str]:
    f = {"none": [], "cinematic": ["curves=master='0/0 0.25/0.21 0.5/0.5 0.75/0.79 1/0.98'", "colorbalance=rs=-.05:bs=.07:rm=.02:bm=-.02:rh=.05:bh=-.06", "eq=saturation=1.05"],
         "golden": ["colorbalance=rs=.03:bs=-.05:rm=.05:bm=-.06:rh=.06:bh=-.09", "eq=saturation=1.08:gamma=1.03"], "cool": ["colorbalance=rs=-.06:bs=.09:rm=-.03:bm=.04", "eq=saturation=.90"],
         "noir": ["hue=s=0", "curves=master='0/0 0.25/0.17 0.5/0.5 0.75/0.85 1/1'"], "bleach": ["eq=saturation=.52:contrast=1.18:brightness=-.01"], "vintage": ["curves=r='0/0.05 0.5/0.52 1/0.96':g='0/0.03 0.5/0.5 1/0.93':b='0/0.09 0.5/0.47 1/0.84'", "eq=saturation=.86"], "vivid": ["eq=saturation=1.25:contrast=1.06"]}[name]
    a = adjust or {}; ex, co, sa, te = (max(-1.0, min(1.0, float(a.get(k, 0)))) for k in ("exposure", "contrast", "saturation", "temperature")); f = list(f)
    if ex or co or sa:
        f.append(f"eq=gamma={2 ** (ex * .8):.4f}:contrast={1 + co * .4:.4f}:saturation={1 + sa:.4f}")
    if te:
        f.append(f"colorbalance=rm={te * .16:.4f}:bm={-te * .16:.4f}:rh={te * .1:.4f}:bh={-te * .1:.4f}")
    if a.get("vignette"):
        f.append("vignette=PI/5.2")
    if a.get("grain"):
        f.append("noise=alls=5:allf=t")
    return f


def encoder(profile: dict, fps: int) -> list[str]:
    fine = profile["quality"] == "final"; g = str(fps * 2)
    if profile["codec"] == "hevc":
        return ["-c:v", "libx265", "-preset", "medium" if fine else "fast", "-crf", "19" if fine else "22", "-tag:v", "hvc1", "-pix_fmt", "yuv420p", "-x265-params", f"log-level=error:keyint={g}:min-keyint={g}:scenecut=0:open-gop=0:repeat-headers=0:colorprim=bt709:transfer=bt709:colormatrix=bt709"]
    return ["-c:v", "libx264", "-preset", "slow" if fine else "medium", "-crf", "16" if fine else "19", "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", g, "-keyint_min", g, "-sc_threshold", "0", "-flags", "+cgop",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
