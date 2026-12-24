"""Conventional Cinema 3D and 2D: drives the isolated Blender process."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from ..config import ROOT, settings
from ..master import profile as P

VERSION = 10                                                # bump to invalidate cached renders after visual changes


class RenderError(RuntimeError):
    retryable = True


class Cancelled(RuntimeError):
    pass


def build_spec(project: dict, scene: dict, shot: dict, look: str, w: int, h: int, aspect: str, fps: int, samples: int, seconds: float, lines: dict) -> dict:
    """Everything that affects the picture, and nothing that does not: this dict is the cache key."""
    chars = {c["name"]: c for c in project["characters"]}; cast = []
    names = [n for n in shot["cast"] if n in chars]
    for i, n in enumerate(names):
        c = chars[n]; act = dict(shot["acts"].get(n) or {"clip": "idle", "emotion": "neutral"}); act.setdefault("clip", "idle"); act["seed"] = int(shot["id"][-4:], 16) % 997 + i
        vis = []
        for d in shot["dialogue"]:
            l = lines.get(d["id"])
            if l and d["speaker"] == n and d.get("extension") not in ("V.O.", "O.S."):
                vis += [[round(a + l["at"], 3), round(b + l["at"], 3), v, s] for a, b, v, s in l["visemes"]]
        act["visemes"] = vis
        keep = ("id", "name", "gender", "age", "skin", "skin_rgb", "hair", "hair_rgb", "facial_hair", "outfit", "top_rgb", "bottom_rgb", "accent_rgb", "shoe_rgb", "eyes", "height", "weight", "muscle", "looseness", "face_seed", "grey")
        cast.append({**{k: c[k] for k in keep if c.get(k) is not None}, "act": act, **({"model_key": c["model"]["key"]} if c.get("model") else {})})
    s = {k: shot.get(k) for k in ("size", "move", "height", "subject", "over", "side", "lens") if shot.get(k) is not None}; s["cast"] = names; s["seed"] = int(shot["id"][-6:], 16) % 9973
    return {"v": VERSION, "look": look, "location": scene["location"], "set_seed": scene.get("set_seed") or scene["place"], "time": scene["time"], "weather": scene.get("weather", ""), "mood": scene.get("mood", "neutral"), "cast": cast, "shot": s, "seconds": round(seconds, 4), "fps": fps,
            "width": w, "height": h, "aspect": P.ASPECTS[aspect][1], "samples": samples, **({"artwork_key": scene["artwork"]} if scene.get("artwork") else {})}


def render(spec: dict, folder: Path, resolve, on_frame=lambda done, total: None, cancelled=lambda: False) -> int:
    """Render missing frames into folder. resolve(key) returns a local file for private assets."""
    folder.mkdir(parents=True, exist_ok=True); run = json.loads(json.dumps(spec)); run["out"] = str(folder)
    if run.pop("artwork_key", None):
        run["artwork"] = str(resolve(spec["artwork_key"]))
    for c in run["cast"]:
        if c.get("model_key"):
            c["model"] = str(resolve(c.pop("model_key")))
    cfg = folder / "spec.json"; cfg.write_text(json.dumps(run)); total = len(run.get("frames") or []) or max(1, round(spec["seconds"] * spec["fps"]))
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    for secret in ("STUDIOVOICE_SESSION_SECRET", "STUDIOVOICE_ADMIN_PASSWORD_HASH"):
        env.pop(secret, None)
    log = folder / "render.log"; started = time.time()
    with open(log, "w") as out:
        p = subprocess.Popen([settings().blender_python or sys.executable, "-m", "studiovoice.blender.render_shot", str(cfg)], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, env=env)
        last = -1
        while p.poll() is None:
            time.sleep(.5); done = len(list(folder.glob("f*.png")))
            if done != last:
                on_frame(done, total); last = done
            if cancelled():
                p.kill(); p.wait(); raise Cancelled()
            if time.time() - started > settings().shot_timeout:
                p.kill(); p.wait(); raise RenderError("This shot exceeded the render time limit. Lower the quality or shorten it.")
    done = len(list(folder.glob("f*.png")))
    if p.returncode or done < total:
        tail = [l for l in log.read_text(errors="replace").splitlines() if "Error" in l or "error" in l][-2:]
        raise RenderError(("Blender ran out of memory. Use a smaller resolution or a larger worker." if p.returncode in (-9, 137) else "Blender stopped: " + (" ".join(tail)[-400:] or f"exit code {p.returncode}")))
    on_frame(total, total); return total
