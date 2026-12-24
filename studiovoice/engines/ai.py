"""AI Cinema: image-to-video on top of a real 3D key frame.

The conventional engine first renders the shot's opening frame. That frame fixes the cast, wardrobe,
set and composition, and the model only adds motion. Characters stay consistent because every shot
starts from the same bodies, and wide or tall formats start from real extra picture.
"""
from __future__ import annotations

import base64
import time
from pathlib import Path

from ..screenplay import catalog as C
from ..speech.voices import ProviderError

VERSION = 1
PROVIDERS = {
    "fal_ltx25_fast": {"label": "LTX-2.5 Fast (fal.ai)", "endpoint": "https://queue.fal.run/lightricks/ltx-2.5/image-to-video/fast", "usd": {720: .09, 1080: .13, 1440: .19, 2160: .30}, "durations": [6, 8, 10, 12, 14, 16, 18, 20], "max_hd": 20, "max_4k": 10},
    "fal_ltx25_pro": {"label": "LTX-2.5 Pro (fal.ai)", "endpoint": "https://queue.fal.run/lightricks/ltx-2.5/image-to-video/pro", "usd": {720: .12, 1080: .17}, "durations": [6, 8, 10], "max_hd": 10, "max_4k": 0},
    "self_hosted": {"label": "Self-hosted model (for example Wan 2.2)", "endpoint": "", "usd": {720: 0, 1080: 0}, "durations": list(range(2, 21)), "max_hd": 20, "max_4k": 20},
}
CAMERA = {"push_in": "dolly_in", "pull_out": "dolly_out", "track_left": "dolly_left", "track_right": "dolly_right", "crane_up": "jib_up", "crane_down": "jib_down", "static": "static"}


def tier(height: int, provider: str) -> int:
    t = sorted(PROVIDERS[provider]["usd"]); return next((x for x in t if x >= height), t[-1])


def clip_seconds(seconds: float, provider: str, res: int) -> int:
    p = PROVIDERS[provider]; top = p["max_hd"] if res <= 1080 else p["max_4k"]; d = next((d for d in p["durations"] if d >= seconds and d <= top), None)
    if d is None:
        raise ProviderError(f"{p['label']} makes clips up to {top} seconds at {res}p; this shot runs {seconds:.1f}s. Split the line or lower the resolution.")
    return d


def cost(seconds: float, height: int, provider: str) -> float:
    r = tier(height, provider); return round(clip_seconds(seconds, provider, r) * PROVIDERS[provider]["usd"][r], 3)


def prompt(project, scene, shot) -> str:
    if shot.get("prompt"):
        return shot["prompt"][:4900]
    who = []
    for c in project["characters"]:
        if c["name"] in shot["cast"]:
            a = shot["acts"].get(c["name"], {}); emo = C.EMOTIONS.get(a.get("emotion", "neutral"), ("neutral",))[0].lower()
            who.append(f"a {c['age']}-year-old Indian {'woman' if c['gender'] == 'female' else 'man'} in {C.OUTFITS.get(c['outfit'], 'clothes').lower()}, {emo}, {C.CLIPS.get(a.get('clip'), ('standing',))[0].lower()}")
    says = any(d.get("extension") != "V.O." for d in shot["dialogue"])
    return (f"Live-action feature film shot. {C.SIZES[shot['size']]} at {C.LOCATIONS[scene['location']][0].lower()}, {C.TIMES[scene['time']][0].lower()}{', ' + C.WEATHER[scene['weather']][0].lower() if scene.get('weather') else ''}. " + (" and ".join(who) + ". " if who else "") + (shot.get("action") or "")[:500] + (" The speaking character talks naturally with small gestures." if says else "")
            + " Photorealistic skin and fabric, motivated light, shallow depth of field, natural motion. Keep every face, costume, prop and the framing exactly as in the first image. No text, no cuts.")


def generate(provider: str, key: str, endpoint: str, image: Path, text: str, seconds: float, height: int, fps: int, move: str, out: Path, cancelled=lambda: False, client=None, poll=4.0) -> dict:
    import httpx
    p = PROVIDERS[provider]; url = endpoint if provider == "self_hosted" else p["endpoint"]
    if provider == "self_hosted" and not url.startswith("https://") and not url.startswith("http://10.") and not url.startswith("http://127."):
        raise ProviderError("The self-hosted endpoint must use https, or be a private 10.x address.")
    if not key:
        raise ProviderError("AI Cinema needs a provider key. Add it in Settings.")
    c = client or httpx.Client(timeout=120, follow_redirects=True); r = tier(height, provider); d = clip_seconds(seconds, provider, r); h = {"Authorization": f"{'Bearer' if provider == 'self_hosted' else 'Key'} {key}"}
    body = {"image_url": "data:image/jpeg;base64," + base64.b64encode(image.read_bytes()).decode(), "prompt": text, "duration": d, "resolution": f"{r}p", "aspect_ratio": "16:9", "fps": 24 if fps in (24, 60) else 25, "generate_audio": False}
    if CAMERA.get(move):
        body["camera_motion"] = CAMERA[move]

    def ok(x, what):
        if x.status_code >= 400:
            raise ProviderError({401: "The AI video provider rejected the key.", 403: "The AI video provider refused access: check the key and your balance.", 402: "Your AI video account is out of credit.", 422: "The AI video provider rejected this shot's settings."}.get(x.status_code, f"AI video {what} failed (HTTP {x.status_code})."), x.status_code in (408, 429) or x.status_code >= 500)
        return x.json()
    job = ok(c.post(url, headers=h, json=body), "request"); start = time.time()
    if "video" not in job:
        while True:
            if cancelled():
                if job.get("cancel_url"):
                    c.put(job["cancel_url"], headers=h)
                from .blender3d import Cancelled
                raise Cancelled()
            st = ok(c.get(job["status_url"], headers=h), "status")
            if st.get("status") == "COMPLETED":
                break
            if st.get("status") in ("FAILED", "ERROR", "CANCELLED"):
                raise ProviderError("The AI model could not generate this shot. Edit its prompt or use the 3D look.")
            if time.time() - start > 1800:
                raise ProviderError("The AI video provider did not finish within 30 minutes.", True)
            time.sleep(poll)
        job = ok(c.get(job["response_url"], headers=h), "result")
    with c.stream("GET", job["video"]["url"]) as s:
        if s.status_code != 200:
            raise ProviderError("The generated clip could not be downloaded.", True)
        with open(out, "wb") as fh:
            for b in s.iter_bytes():
                fh.write(b)
    return {"provider": provider, "clip_seconds": d, "usd": round(d * p["usd"][r], 3), "resolution": r}
