"""AI Cinema: photoreal film built on the 3D layout.

1. Casting   an image model photographs each character once. The owner approves one face.
2. Frames    the 3D engine lays out the shot; the image model turns that layout into a photograph with
             the approved faces, the costumes from the Cast page and the scene's own look.
3. Motion    a video model animates the approved frame. When somebody speaks on camera, the recorded
             voice drives the lips.

Frames cost cents and video costs dollars, so the owner sees and approves frames first. The film then
uses exactly those frames.
"""
from __future__ import annotations

import base64
import math
import re
import time
from pathlib import Path

from ..screenplay import catalog as C
from ..speech.voices import ProviderError

VERSION = 2
FAL = "https://queue.fal.run/"
IMAGE = {"new": FAL + "google/nano-banana-3", "edit": FAL + "google/nano-banana-3/edit", "usd": {"2K": .08, "4K": .16}}      # listed price plus reference images, rounded up
LIPS = {"endpoint": FAL + "minimax/h3-max/lip-sync/image-to-video", "usd": {480: .05, 768: .08, 1080: .16, 1440: .32}, "name": {480: "480P", 768: "768P", 1080: "1080P", 1440: "2K"}, "min": 5, "max": 60}
PROVIDERS = {
    "fal_ltx25_fast": {"label": "Standard: LTX-2.5 Fast, H3 Max for speech", "endpoint": FAL + "lightricks/ltx-2.5/image-to-video/fast", "usd": {720: .09, 1080: .13, 1440: .19, 2160: .30}, "durations": [6, 8, 10, 12, 14, 16, 18, 20], "max_hd": 20, "max_4k": 10, "speech": "h3"},
    "fal_ltx25_pro": {"label": "Better motion: LTX-2.5 Pro, H3 Max for speech", "endpoint": FAL + "lightricks/ltx-2.5/image-to-video/pro", "usd": {720: .12, 1080: .17}, "durations": [6, 8, 10], "max_hd": 10, "max_4k": 0, "speech": "h3"},
    "fal_seedance26": {"label": "Premium: Seedance 2.6 for motion and speech", "endpoint": FAL + "bytedance/seedance-2.6/reference-to-video", "usd": {720: .51, 1080: 1.25, 2160: 2.03}, "durations": list(range(4, 31)), "max_hd": 30, "max_4k": 30, "speech": "own"},
    "self_hosted": {"label": "Self-hosted motion model (for example Wan 2.2)", "endpoint": "", "usd": {720: 0, 1080: 0}, "durations": list(range(2, 21)), "max_hd": 20, "max_4k": 20, "speech": None},
}
CAMERA = {"push_in": "dolly_in", "pull_out": "dolly_out", "track_left": "dolly_left", "track_right": "dolly_right", "crane_up": "jib_up", "crane_down": "jib_down", "static": "static"}
SMALL = ("establishing", "wide", "full")                     # faces too small for lip-sync to matter
FILM = "a frame from a live-action Indian feature film, photographed on a large-format digital cinema camera with prime lenses. Real skin with pores and natural asymmetry, real hair strands, real woven cloth with weight and creases, weathered real materials, motivated natural light, gentle film contrast"


def tier(height: int, usd: dict) -> int:
    t = sorted(usd); return next((x for x in t if x >= height), t[-1])


def speakers(shot) -> list[str]:
    return list(dict.fromkeys(d["speaker"] for d in shot["dialogue"] if d.get("extension") not in ("V.O.", "O.S.") and d["speaker"] in shot["cast"]))


def route(shot, provider: str) -> str:
    """motion, h3 or own: which model films this shot."""
    return PROVIDERS[provider]["speech"] if speakers(shot) and shot["size"] not in SMALL and PROVIDERS[provider]["speech"] else "motion"


def staged(shot, provider: str) -> dict:
    """The lip-sync model animates one face, so a spoken shot is framed on its speaker alone."""
    who = speakers(shot); return {**shot, "cast": [who[0]], "subject": who[0], "over": None} if route(shot, provider) == "h3" else shot


def problem(shot, provider: str) -> str | None:
    if route(shot, provider) == "h3" and len(speakers(shot)) > 1:
        return "has two people speaking. Use the Premium provider, or widen the framing"
    return None


def clip_seconds(seconds: float, provider: str, res: int) -> int:
    p = PROVIDERS[provider]; top = p["max_hd"] if res <= 1440 else p["max_4k"]; d = next((d for d in p["durations"] if d >= seconds - .02 and d <= top), None)
    if d is None:
        raise ProviderError(f"This AI video model makes clips up to {top} seconds at {res}p; this shot runs {seconds:.1f}s. Split the line or lower the resolution.")
    return d


def cost(shot, seconds: float, height: int, provider: str) -> float:
    """Most this shot can cost: its frame plus its clip."""
    frame = IMAGE["usd"]["2K"]
    if route(shot, provider) == "h3":
        if seconds > LIPS["max"]:
            raise ProviderError(f"A spoken AI shot can run {LIPS['max']} seconds at most; this one runs {seconds:.1f}s. Split the line.")
        s = max(LIPS["min"], seconds) + .1; return round(frame + s * LIPS["usd"][tier(height, LIPS["usd"])] * (1.2 if s > 15 else 1), 3)
    p = PROVIDERS[provider]; r = tier(height, p["usd"]); return round(frame + clip_seconds(seconds, provider, r) * p["usd"][r], 3)


# ---- words ---------------------------------------------------------------------------------
def colour(rgb) -> str:
    return min((k for k in C.COLORS if k.isascii()), key=lambda k: sum((a - b) ** 2 for a, b in zip(C.COLORS[k], rgb))) if rgb else ""


def person(c) -> str:
    woman = c["gender"] == "female"; hair = C.HAIR.get(c.get("hair"), "short").lower(); face = C.FACIAL.get(c.get("facial_hair"), "").lower()
    dress = {"saree": f"a {colour(c.get('top_rgb'))} sari with a {colour(c.get('accent_rgb')) or 'woven'} border and a fitted blouse, draped the South Indian way", "lungi": f"a {colour(c.get('top_rgb'))} shirt and a {colour(c.get('bottom_rgb')) or 'white'} lungi"}.get(c["outfit"], f"a {colour(c.get('top_rgb'))} {C.OUTFITS.get(c['outfit'], 'shirt').lower()}".replace("  ", " "))
    build = "slim" if c.get("weight", .5) < .35 else "heavy-set" if c.get("weight", .5) > .65 else "average build"
    return (f"a {c['age']}-year-old Indian {'woman' if woman else 'man'}, {build}, {C.SKIN.get(c.get('skin'), 'brown').lower()} skin, {c.get('eyes', 'brown')} eyes, {hair} hair" + (f", {face}" if face and not woman and face != "clean-shaven" else "") + ", wearing " + re.sub(r"\ba (?=[aeiou])", "an ", dress) + (f". Script: {note(c)}" if note(c) else ""))


def note(c) -> str:
    """What the script or the owner says about a person, without the name and age the prompt already gives."""
    t = (c.get("description") or "").strip(); m = re.match(re.escape(c["name"]) + r"\s*(?:\([^)]*\))?\s*,?\s*", t, re.I)
    if m:
        t = re.split(r"(?<=[.!?।])\s", t[m.end():])[0]
    return t.strip(" .,;")[:300]


def casting_prompt(c) -> str:
    return f"Casting photograph for a live-action Indian feature film: {person(c)}. One person, waist up, facing the camera with a calm natural expression, arms relaxed, plain mid-grey studio backdrop, soft window light. A real, distinctive, believable face, not a model or a celebrity. Real skin with pores and natural asymmetry, real hair strands, real cloth. Photograph, not an illustration or a 3D render. No text."


def place(scene) -> str:
    return f"{(scene.get('place') or C.LOCATIONS[scene['location']][0]).capitalize()} ({C.LOCATIONS[scene['location']][0].lower()}), {C.TIMES[scene['time']][0].lower()}" + (f", {C.WEATHER[scene['weather']][0].lower()}" if scene.get("weather") else "")


def acting(project, shot) -> str:
    out = []
    for n in shot["cast"]:
        a = shot["acts"].get(n, {}); feel = C.EMOTIONS.get(a.get("emotion", "neutral"), ("calm",))[0].lower(); out.append(f"{n}: {'calm' if feel == 'neutral' else feel}, action: {C.CLIPS.get(a.get('clip'), ('stand',))[0].lower()}")
    return "; ".join(out)


def frame_prompt(project, scene, shot, faces: list[str], anchor: bool, base: bool) -> str:
    chars = {c["name"]: c for c in project["characters"]}; n = 2; t = [f"Make {FILM}.", "Image 1 is a rough 3D layout of the shot. Keep its camera angle, framing, number of people, their positions, poses, gaze and light direction. Replace every face, body, garment, object and surface with a real photographed one: nothing may look computer-generated."]
    for who in faces:
        t.append(f"Image {n} is {who}: use exactly this person's face, hair and skin for {who}, {person(chars[who])}."); n += 1
    if base:
        t.append(f"Image {n} is the same moment already photographed and approved. Match its people, costumes, objects, sky and light exactly. Where this frame shows more picture, continue the same real scenery into it."); n += 1
    elif anchor:
        t.append(f"Image {n} is another shot of this scene. Keep the same place, props, costumes, weather and light."); n += 1
    t.append(f"Place: {place(scene)}. {C.SIZES[shot['size']]} shot.")
    if scene.get("scenery"):
        t.append(f"The script describes the place: {scene['scenery']}")
    t.append("The layout only suggests the scenery. Where the words describe the place differently, follow the words, and build a rich, lived-in, real location.")
    if shot["cast"]:
        t.append(acting(project, shot) + ".")
    else:
        t.append("Nobody is in the shot.")
    if shot.get("action"):
        t.append("What happens: " + shot["action"].strip()[:500].rstrip(".") + ".")
    if shot.get("prompt"):
        t.append("Director's note, which comes first if anything conflicts: " + shot["prompt"].strip()[:1500].rstrip(".") + ".")
    return " ".join(t) + " No text, captions, borders or watermark."


def motion_prompt(project, scene, shot, speech: bool, faces: list[str]) -> str:
    """For the motion models. References are named the way Seedance expects; other models ignore them."""
    who = speakers(shot); t = []
    if faces is not None:
        t.append("@Image1 is the exact opening frame: start on it and keep its people, costumes, place, light and framing.")
        t += [f"@Image{i + 2} shows {n}'s face." for i, n in enumerate(faces)]
    t.append(f"Live-action film shot at {place(scene)}. " + (acting(project, shot) + ". " if shot["cast"] else "") + (shot.get("action") or "").strip()[:500])
    if speech:
        t.append(f"@Audio1 is the recorded dialogue, spoken by {' and then '.join(who)}. The lips match it exactly, with small natural gestures. Everyone else listens with a closed mouth.")
    elif shot["cast"]:
        t.append("Nobody speaks. Mouths stay closed.")
    if shot.get("prompt"):
        t.append(shot["prompt"].strip()[:1500])
    return " ".join(t) + f" Camera: {C.MOVES[shot['move']].lower()}. Natural weight and motion, cloth and hair moving in light air. Faces, hands and costumes stay unchanged from first frame to last. No cuts, no text."


# ---- calls ---------------------------------------------------------------------------------
def uri(f: Path) -> str:
    kind = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".mp3": "audio/mpeg"}[f.suffix.lower()]; return f"data:{kind};base64," + base64.b64encode(f.read_bytes()).decode()


def queue(url: str, key: str, body: dict, out: Path, pick, cancelled=lambda: False, client=None, poll=3.0, bearer=False):
    """Submit, wait, download. pick(result) returns the file's address."""
    import httpx
    if not key:
        raise ProviderError("AI Cinema needs a provider key. Add it in Settings.")
    c = client or httpx.Client(timeout=180, follow_redirects=True); h = {"Authorization": f"{'Bearer' if bearer else 'Key'} {key}"}

    def ok(x, what):
        if x.status_code >= 400:
            raise ProviderError({401: "The AI provider rejected the key.", 403: "The AI provider refused access: check the key and your balance.", 402: "Your AI provider account is out of credit.", 422: "The AI provider rejected this shot. Its safety filter or its limits may not allow the picture or the words: change the shot and try again."}.get(x.status_code, f"AI {what} failed (HTTP {x.status_code})."), x.status_code in (408, 429) or x.status_code >= 500)
        return x.json()
    job = ok(c.post(url, headers=h, json=body), "request"); start = time.time()
    if "status_url" in job:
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
                raise ProviderError("The AI model could not make this shot. Change its note or framing and try again.")
            if time.time() - start > 1800:
                raise ProviderError("The AI provider did not finish within 30 minutes.", True)
            time.sleep(poll)
        job = ok(c.get(job["response_url"], headers=h), "result")
    try:
        src = pick(job)
    except (KeyError, IndexError, TypeError):
        raise ProviderError("The AI provider returned no picture. Its safety filter may have stopped it: change the shot and try again.") from None
    with c.stream("GET", src) as s:
        if s.status_code != 200:
            raise ProviderError("The generated file could not be downloaded.", True)
        with open(out, "wb") as fh:
            for b in s.iter_bytes():
                fh.write(b)


def photograph(key: str, text: str, refs: list[Path], aspect: str, size: str, seed: int, out: Path, cancelled=lambda: False, **kw):
    body = {"prompt": text, "aspect_ratio": aspect, "resolution": size, "num_images": 1, "output_format": "png", "seed": seed, "thinking_level": "medium", "limit_generations": True}
    if refs:
        body["image_urls"] = [uri(r) for r in refs]
    queue(IMAGE["edit" if refs else "new"], key, body, out, lambda j: j["images"][0]["url"], cancelled, **kw)


def animate(provider: str, key: str, endpoint: str, frame: Path, text: str, seconds: float, height: int, fps: int, move: str, out: Path, faces=(), audio: Path | None = None, kind="motion", cancelled=lambda: False, **kw) -> dict:
    p = PROVIDERS[provider]
    if kind == "h3":
        r = tier(height, LIPS["usd"]); body = {"image_url": uri(frame), "audio_url": uri(audio), "resolution": LIPS["name"][r], "enable_transcription": True}; url = LIPS["endpoint"]
    elif provider == "fal_seedance26":
        r = tier(height, p["usd"]); url = p["endpoint"]; body = {"prompt": text, "task": "reference", "image_urls": [uri(frame), *[uri(f) for f in faces]], "resolution": "4k" if r == 2160 else f"{r}p", "duration": str(clip_seconds(seconds, provider, r)), "aspect_ratio": "16:9", "generate_audio": bool(audio), "bitrate_mode": "high"}
        if audio:
            body["audio_urls"] = [uri(audio)]
    else:
        url = endpoint if provider == "self_hosted" else p["endpoint"]
        if provider == "self_hosted" and not url.startswith(("https://", "http://10.", "http://127.")):
            raise ProviderError("The self-hosted endpoint must use https, or be a private 10.x address.")
        r = tier(height, p["usd"]); body = {"image_url": uri(frame), "prompt": text[:4900], "duration": clip_seconds(seconds, provider, r), "resolution": f"{r}p", "aspect_ratio": "16:9", "fps": 24 if fps in (24, 60) else 25, "generate_audio": False}
        if CAMERA.get(move):
            body["camera_motion"] = CAMERA[move]
    queue(url, key, body, out, lambda j: j["video"]["url"], cancelled, bearer=provider == "self_hosted" and kind != "h3", **kw)
    return {"provider": provider, "model": kind, "resolution": r}


def audio_seconds(seconds: float, kind: str) -> float:
    return max(LIPS["min"] + .1 if kind == "h3" else 1.9, math.ceil(seconds * 1000) / 1000)
