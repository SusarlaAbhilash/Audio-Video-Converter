"""HTTP API and static front end. Interactive reference at /api/docs when signed in locally."""
from __future__ import annotations

import json
import io
import logging
import mimetypes
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from .. import pipeline as PL
from .. import projects as PR
from ..audio import mix, synth
from ..config import ROOT, settings
from ..engines import ai, imported
from ..master import profile as P
from ..master import subtitles as S
from ..screenplay import catalog as C
from ..screenplay import director, parser
from ..speech import lexicon
from ..speech import voices as V
from ..store.blobs import blobs
from ..store.db import db, new_id, now, patch
from . import auth

LOG = logging.getLogger("studiovoice.api"); VERSION = "2.0.0"
app = FastAPI(title="StudioVoice", version=VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
api = APIRouter(prefix="/api"); Owner = Depends(auth.owner)


@app.middleware("http")
async def harden(request: Request, call_next):
    rid = uuid.uuid4().hex[:12]; t = time.time()
    try:
        r = await call_next(request)
    except Exception:
        LOG.exception("unhandled %s %s [%s]", request.method, request.url.path, rid); r = JSONResponse({"detail": f"Something went wrong on the server. Reference {rid}."}, 500)
    r.headers.update({"X-Request-Id": rid, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                      "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data: https://storage.googleapis.com; media-src 'self' blob: https://storage.googleapis.com; connect-src 'self' https://storage.googleapis.com; style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    if settings().cookie_secure:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/") and "cache-control" not in r.headers:
        r.headers["Cache-Control"] = "no-store"
    if request.url.path.startswith("/api/"):
        LOG.info("%s %s %s %.0fms [%s]", request.method, request.url.path, r.status_code, (time.time() - t) * 1000, rid)
    return r


@app.exception_handler(RequestValidationError)
async def invalid(_, e: RequestValidationError):
    x = e.errors()[0]; where = ".".join(str(p) for p in x["loc"] if p != "body"); return JSONResponse({"detail": f"{where or 'Request'}: {x['msg']}"}, 422)


@app.exception_handler(PL.Refused)
@app.exception_handler(imported.ClipError)
@app.exception_handler(director.TooLong)
async def refused(_, e):
    return JSONResponse({"detail": str(e)}, 422)


def project(pid: str, owner: str) -> dict:
    p = PR.get(owner, pid)
    if not p:
        raise HTTPException(404, "That film was not found.")
    return p


# ---- service ----------------------------------------------------------------------------------
@api.get("/health")
def health():
    ok, detail = True, {}
    try:
        db().get("stats", "render"); detail["database"] = "ok"
    except Exception as e:
        ok, detail["database"] = False, type(e).__name__
    return JSONResponse({"ok": ok, "version": VERSION, **detail}, 200 if ok else 503)


@api.get("/status")
def status(owner: str = Owner):
    w = [x for x in db().query("workers") if x["seen"] > now() - 60]; pools = {p for x in w for p in x["pools"]}; q = db().query("tasks", status="queued", limit=500); u = db().get("usage", "render-" + time.strftime("%Y-%m-%d")) or {}; cfg = PL.owner_settings(owner)
    return {"api": True, "workers": [{"id": x["id"], "device": x["device"], "pools": x["pools"]} for x in w], "render": "render" in pools, "speech": "cpu" in pools, "voices_installed": bool(V.Kokoro.directory()), "gpu": any(x["device"] != "CPU" for x in w), "sarvam": bool(PL.secret(owner, "sarvam")), "ai_cinema": bool(PL.secret(owner, "ai_video")),
            "queued": len(q), "render_minutes_today": round(u.get("minutes", 0), 1), "render_minutes_cap": settings().daily_render_minutes, "ai_spent_usd": (db().get("usage", owner + time.strftime("-%Y-%m")) or {}).get("ai_usd", 0), "ai_cap_usd": cfg.get("ai_budget_usd", settings().ai_budget_usd)}


@api.get("/catalog")
def catalog(owner: str = Owner):
    lab = lambda d, i=0: [{"id": k, "label": v if isinstance(v, str) else v[i]} for k, v in d.items()]
    return {"version": VERSION, "locations": [{"id": k, "label": v[0], "interior": v[1]} for k, v in C.LOCATIONS.items()], "times": lab(C.TIMES), "weather": lab(C.WEATHER), "sizes": lab(C.SIZES), "moves": lab(C.MOVES), "heights": lab(C.HEIGHTS), "emotions": lab(C.EMOTIONS), "clips": lab(C.CLIPS), "looks": lab(C.LOOKS),
            "outfits": lab(C.OUTFITS), "hair": lab(C.HAIR), "skin": lab(C.SKIN), "facial": lab(C.FACIAL), "eyes": [{"id": e, "label": e.title()} for e in C.EYES], "moods": lab(C.MOODS), "effects": [{"id": "builtin:" + k, "label": v[0]} for k, v in synth.EFFECTS.items()],
            "resolutions": lab(P.RESOLUTIONS), "aspects": [{"id": k, "label": v[0], "ratio": v[1]} for k, v in P.ASPECTS.items()], "codecs": lab(P.CODECS), "audio": lab(P.AUDIO), "loudness": lab(mix.TARGET_LABELS), "quality": lab(P.QUALITY), "grades": lab(P.GRADES), "rasters": {r: {a: P.raster(r, a) for a in P.ASPECTS} for r in P.RESOLUTIONS},
            "languages": lab(S.LANGUAGES), "voices": V.catalogue(), "ai_providers": [{"id": k, "label": v["label"], "usd": v["usd"]} for k, v in ai.PROVIDERS.items()]}


# ---- projects ---------------------------------------------------------------------------------
class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sample: bool = False


@api.get("/projects")
def projects(owner: str = Owner):
    keep = ("id", "name", "created", "updated", "stats", "poster"); return sorted(({k: p.get(k) for k in keep} for p in db().query("projects", owner=owner) if not p.get("deleting")), key=lambda p: -p["updated"])


@api.post("/projects", status_code=201)
def create_project(b: NewProject, owner: str = Owner):
    p = PR.create(owner, b.name)
    if b.sample:
        p = PR.save_part(p, "script", (ROOT / "samples/the_last_letter.fountain").read_text(encoding="utf-8"), script_rev=1)
        PR.save_part(p, "translations", json.loads((ROOT / "samples/the_last_letter.translations.json").read_text(encoding="utf-8")))
    return PR.full(p)


@api.get("/projects/{pid}")
def read_project(pid: str, owner: str = Owner):
    return PR.full(project(pid, owner))


class Character(BaseModel):
    model_config = {"extra": "forbid"}
    id: str = Field(max_length=40); name: str = Field(min_length=1, max_length=60); gender: Literal["female", "male"]; gender_confirmed: bool = True; age: int = Field(ge=4, le=100); description: str = Field("", max_length=2000)
    skin: str = "wheatish"; skin_rgb: list[float] | None = None; hair: str = "short"; hair_rgb: list[float] | None = None; facial_hair: str = "none"; outfit: str = "shirt"; top_rgb: list[float]; bottom_rgb: list[float]; accent_rgb: list[float]; shoe_rgb: list[float] | None = None; eyes: str = "brown"
    height: float = Field(.5, ge=0, le=1); weight: float = Field(.5, ge=0, le=1); muscle: float = Field(.5, ge=0, le=1); looseness: float = Field(.5, ge=0, le=1); grey: float | None = Field(None, ge=0, le=1); face_seed: str | None = Field(None, max_length=60); speech_speed: float = Field(1.0, ge=.6, le=1.6)
    metadata: dict = {}; voices: dict[str, str] = {}; references: list[dict] = []; photo: dict | None = None; model: dict | None = None; history: list[dict] = []


class ProjectEdit(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = Field(None, min_length=1, max_length=120); script: str | None = Field(None, max_length=1_500_000); script_rev: int | None = None; characters: list[Character] | None = Field(None, max_length=200); edit: dict[str, Any] | None = None; sound: dict[str, Any] | None = None; master: dict[str, Any] | None = None; pace: Literal["slow", "normal", "fast"] | None = None
    translations: dict[str, dict[str, str]] | None = None


def table(v, t, what):
    if v not in t:
        raise HTTPException(422, f"Unknown {what} “{v}”.")


@api.put("/projects/{pid}")
def edit_project(pid: str, b: ProjectEdit, owner: str = Owner):
    p = project(pid, owner); f: dict = {}
    if b.name is not None:
        f["name"] = b.name.strip()
    if b.pace:
        f["pace"] = b.pace
    if b.characters is not None:
        names = [c.name for c in b.characters]
        if len(set(names)) != len(names):
            raise HTTPException(422, "Two characters have the same name.")
        for c in b.characters:
            for v, t, w in ((c.skin, C.SKIN, "skin tone"), (c.hair, C.HAIR, "hair style"), (c.facial_hair, C.FACIAL, "facial hair"), (c.outfit, C.OUTFITS, "outfit")):
                table(v, t, w)
            for l, vid in c.voices.items():
                try:
                    v = V.get(vid)
                except ValueError as e:
                    raise HTTPException(422, str(e)) from None
                if l not in v["languages"]:
                    raise HTTPException(422, f"{v['name']} cannot speak {l.upper()}.")
            for ref in c.references + [x for x in (c.model, c.photo) if x]:
                m = db().get("media", ref.get("media", ""))
                if not m or m["owner"] != owner or m["project"] != pid or m["key"] != ref.get("key"):
                    raise HTTPException(422, f"A picture or model attached to {c.name} is not in this film's library.")
        f["characters"] = [c.model_dump(exclude_none=True) for c in b.characters]
    if b.edit is not None:
        e = {**p["edit"], **{k: v for k, v in b.edit.items() if k in PR.DEFAULT_EDIT}}; table(e["grade"], P.GRADES, "grade")
        if e.get("burn_in"):
            table(e["burn_in"], S.LANGUAGES, "language")
        for k in ("opening_title", "opening_by", "end_card"):
            e[k] = str(e.get(k) or "")[:200]
        f["edit"] = e
    if b.sound is not None:
        s = {**p["sound"], **{k: v for k, v in b.sound.items() if k in PR.DEFAULT_SOUND}}
        for q in s["cues"]:
            try:
                q.update(start=max(0.0, float(q["start"])), gain=max(-60.0, min(12.0, float(q.get("gain", 0)))), azimuth=max(-180.0, min(180.0, float(q.get("azimuth", 0)))))
            except (KeyError, TypeError, ValueError):
                raise HTTPException(422, "A sound cue has an invalid time, level or position.") from None
            if q["source"].startswith("builtin:"):
                table(q["source"][8:], synth.EFFECTS, "effect")
            else:
                m = db().get("media", q["source"])
                if not m or m["owner"] != owner or m["kind"] != "audio":
                    raise HTTPException(422, "A sound cue refers to audio that is not in your library.")
        for m in s["scene_music"].values():
            table(m, C.MOODS, "music mood")
        f["sound"] = s
    if b.master is not None:
        m = {**p["master"], **{k: v for k, v in b.master.items() if k in PR.DEFAULT_MASTER}}
        try:
            P.normalize(m)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        table(m["look"], C.LOOKS, "look"); [table(l, S.LANGUAGES, "language") for l in m["subtitles"]]; f["master"] = m
    if b.translations is not None:
        [table(l, S.LANGUAGES, "language") for l in b.translations]; PR.save_json(f"projects/{pid}/translations.json", b.translations)
    if b.script is not None:
        if b.script_rev is not None and b.script_rev != p["script_rev"]:
            raise HTTPException(409, "This script was changed on another device. Reload to see the newer version.")
        PR.save_json(f"projects/{pid}/script.json", b.script); f["script_rev"] = p["script_rev"] + 1
    p = patch("projects", pid, **f); return {k: p[k] for k in ("id", "name", "updated", "script_rev", "characters", "edit", "sound", "master", "pace")}


@api.delete("/projects/{pid}", status_code=204)
def delete_project(pid: str, owner: str = Owner):
    p = project(pid, owner)
    for j in db().query("jobs", project=pid, status="running"):
        PL.cancel(j)
    PR.delete(p); return Response(status_code=204)


@api.post("/import-script")
def import_script(file: UploadFile = File(...), owner: str = Owner):
    data = file.file.read(12_000_001)
    if len(data) > 12_000_000:
        raise HTTPException(413, "Screenplay files can be up to 12 MB.")
    try:
        return {"name": file.filename, "script": parser.read_file(file.filename or "script.txt", data)}
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


class Break(BaseModel):
    keep_edits: bool = True


@api.post("/projects/{pid}/storyboard")
def make_storyboard(pid: str, b: Break, owner: str = Owner):
    p = PR.full(project(pid, owner)); parsed = parser.parse(p["script"])
    if not parsed["elements"]:
        raise HTTPException(422, "Write or import a screenplay first.")
    board = director.plan(p["script"], parsed, p.get("pace", "normal"), bool(p["sound"].get("narrate_actions")), settings().max_shots); board = director.merge(p["storyboard"] if b.keep_edits else None, board); board["script_rev"] = p["script_rev"]; chars = director.bible(p["script"], parsed, p["characters"])
    PR.save_json(f"projects/{pid}/storyboard.json", board); edit = {**p["edit"]}
    if board["title"].get("title") and not edit.get("opening_title"):
        edit["opening_title"] = board["title"]["title"]; edit["opening_by"] = board["title"].get("author", "")
    patch("projects", pid, characters=chars, edit=edit, storyboard_rev=p["storyboard_rev"] + 1, stats={"scenes": board["scene_count"], "shots": board["shot_count"], "seconds": board["seconds"], "characters": len(chars)}); return PR.full(PR.get(owner, pid))


class ShotEdit(BaseModel):
    changes: dict[str, Any]


CHECKS = {"size": C.SIZES, "move": C.MOVES, "height": C.HEIGHTS}
SCENE_CHECKS = {"location": C.LOCATIONS, "time": C.TIMES, "weather": C.WEATHER, "mood": C.MOODS}


def board_edit(p, fn):
    key = f"projects/{p['id']}/storyboard.json"; b = PR.load_json(key)
    if not b:
        raise HTTPException(409, "Create the storyboard first.")
    fn(b); b["seconds"] = round(sum(h["seconds"] for s in b["scenes"] for h in s["shots"] if not h.get("disabled")), 1); PR.save_json(key, b); patch("projects", p["id"], storyboard_rev=p["storyboard_rev"] + 1); return b


class ClipEdit(BaseModel):
    model_config = {"extra": "forbid"}
    media: str = Field(max_length=60); sound: Literal["clip", "voices"] | None = None; fit: Literal["fill", "fit"] | None = None; gain: float | None = Field(None, ge=-18, le=18); say: tuple[float, float] | None = None


def attach_clip(p: dict, sid: str, want: Any, owner: str) -> dict | None:
    """Turn what the browser asks for into a checked clip record. Paths and lengths come from the file, never from the request."""
    shot = next((h for s in (PR.load_json(f"projects/{p['id']}/storyboard.json") or {"scenes": []})["scenes"] for h in s["shots"] if h["id"] == sid), None)
    if not shot:
        raise HTTPException(404, "That shot no longer exists. Reload the storyboard.")
    if want is None:
        return None
    try:
        b = ClipEdit.model_validate(want)
    except ValidationError as e:
        x = e.errors()[0]; raise HTTPException(422, f"clip.{'.'.join(map(str, x['loc']))}: {x['msg']}") from None
    m = db().get("media", b.media); old = shot.get("clip")
    if not m or m["owner"] != owner or m["project"] != p["id"] or m["kind"] != "video" or m["meta"].get("role") != "upload":
        raise HTTPException(422, "Choose a video that you uploaded to this film.")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / ("clip" + Path(m["key"]).suffix); same = old and old["media"] == b.media
        if not same or (b.fit and b.fit != old["fit"]):
            if not blobs().exists(m["key"]):
                raise HTTPException(422, "That video is no longer in the library. Import it again.")
            blobs().get(m["key"], f)
        clip = dict(old) if same else imported.describe(f, m); clip.update({k: v for k, v in b.model_dump(exclude={"media"}).items() if v is not None})
        if clip["sound"] == "clip" and not clip["has_sound"]:
            raise HTTPException(422, "This clip has no sound of its own. Keep the StudioVoice voices for this shot.")
        a, z = (max(0.0, min(clip["seconds"], float(x))) for x in clip["say"])
        if z - a < .2:
            raise HTTPException(422, "Speaking must end after it starts, inside the clip.")
        clip["say"] = [round(a, 2), round(z, 2)]
        if not old:
            clip["before"] = [shot["seconds"], bool(shot.get("locked_seconds"))]
        elif not same:
            clip["before"] = old.get("before")
        if f.exists():
            PL.clip_frame(p["id"], {**shot, "clip": clip}, f)
    return clip


@api.patch("/projects/{pid}/shots/{sid}")
def edit_shot(pid: str, sid: str, b: ShotEdit, owner: str = Owner):
    p = project(pid, owner); ch = {k: v for k, v in b.changes.items() if k in director.EDITABLE}; names = {c["name"] for c in p["characters"]}
    for k, t in CHECKS.items():
        if k in ch:
            table(ch[k], t, k)
    if "take" in ch:
        ch["take"] = max(0, min(999, int(ch["take"])))
    if "seconds" in ch:
        ch["seconds"] = round(max(.5, min(60.0, float(ch["seconds"]))), 2); ch["locked_seconds"] = True
    if "clip" in ch:
        ch["clip"] = attach_clip(p, sid, ch["clip"], owner)
    for n in ch.get("cast") or []:
        table(n, names, "character")
    for k in ("subject", "over"):
        if ch.get(k):
            table(ch[k], names, "character")
    for n, a in (ch.get("acts") or {}).items():
        table(n, names, "character"); table(a.get("clip", "idle"), C.CLIPS, "action"); table(a.get("emotion", "neutral"), C.EMOTIONS, "emotion")
    got = []

    def fn(board):
        for s in board["scenes"]:
            for h in s["shots"]:
                if h["id"] == sid:
                    old, clip = h.get("clip"), ch.get("clip", h.get("clip"))
                    if clip and (not old or old["media"] != clip["media"]) and "seconds" not in ch:
                        ch.update(seconds=round(clip["seconds"], 2), locked_seconds=True)
                    if old and "clip" in ch and not clip and old.get("before"):
                        ch["seconds"], ch["locked_seconds"] = old["before"]
                    if clip:                                # a clip cannot run longer than it is, or than it can be slowed
                        ch["seconds"] = round(min(ch.get("seconds", h["seconds"]), clip["seconds"] * (1 if clip["sound"] == "clip" else imported.MAX_SLOW)), 2)
                    h.update(ch); h["edited"] = sorted(set(h.get("edited", [])) | set(ch)); got.append(h)
                    for n in h["cast"]:
                        h["acts"].setdefault(n, {"clip": "idle", "emotion": "neutral"})
        if not got:
            raise HTTPException(404, "That shot no longer exists. Reload the storyboard.")
    board_edit(p, fn)
    if "clip" in ch and not ch["clip"]:
        PL.set_frame(pid, sid, None)                        # the old drawing no longer matches: draw it again
    return got[0]


@api.patch("/projects/{pid}/scenes/{sid}")
def edit_scene(pid: str, sid: str, b: ShotEdit, owner: str = Owner):
    p = project(pid, owner); ch = {k: v for k, v in b.changes.items() if k in director.SCENE_EDITABLE}; got = []
    for k, t in SCENE_CHECKS.items():
        if k in ch:
            table(ch[k], t, k)
    if "location" in ch:
        ch["interior"] = C.LOCATIONS[ch["location"]][1]
    if ch.get("artwork"):
        m = next((m for m in db().query("media", project=pid, kind="image") if m["key"] == ch["artwork"]), None)
        if not m:
            raise HTTPException(422, "Choose a picture from this film's library.")

    def fn(board):
        for s in board["scenes"]:
            if s["id"] == sid:
                s.update(ch); s["location_guessed"] = False; s["edited"] = sorted(set(s.get("edited", [])) | set(ch)); got.append(s)
        if not got:
            raise HTTPException(404, "That scene no longer exists. Reload the storyboard.")
    board_edit(p, fn); return got[0]


@api.get("/projects/{pid}/previews")
def previews(pid: str, owner: str = Owner):
    project(pid, owner); d = db().get("previews", pid) or {"frames": {}}; return {k: f"/api/projects/{pid}/previews/{v.rsplit('/', 1)[1]}" for k, v in d["frames"].items()}


@api.get("/projects/{pid}/previews/{name}")
def preview_image(pid: str, name: str, owner: str = Owner):
    project(pid, owner)
    if not re.fullmatch(r"[0-9a-f]{32}\.jpg", name) or not blobs().exists(k := f"projects/{pid}/previews/{name}"):
        raise HTTPException(404, "Not found")
    return StreamingResponse(blobs().read_range(k, 0, blobs().size(k) - 1), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


# ---- media --------------------------------------------------------------------------------------
KINDS = {"image": {".png", ".jpg", ".jpeg", ".webp"}, "audio": {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"}, "video": {".mp4", ".webm", ".mov", ".mkv"}, "model": {".glb", ".gltf", ".fbx"}, "subtitle": {".srt"}}


def verify(kind: str, path: Path, name: str) -> dict:
    """Trust the bytes, not the browser's content type."""
    from ..master import media as MD
    if kind == "image":
        import cv2
        im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if im is None:
            raise HTTPException(422, f"“{name}” is not a readable picture.")
        return {"width": im.shape[1], "height": im.shape[0], "transparent": im.ndim == 3 and im.shape[2] == 4 and bool(im[..., 3].min() < 250)}
    if kind == "model":
        head = path.read_bytes()[:20]
        if not (head[:4] == b"glTF" or head[:18] == b"Kaydara FBX Binary" or head.lstrip()[:1] == b"{"):
            raise HTTPException(422, f"“{name}” is not a GLB, glTF or binary FBX file.")
        return {}
    if kind == "subtitle":
        return {}
    try:
        i = MD.probe(path)
    except MD.MediaError:
        raise HTTPException(422, f"“{name}” could not be read as {kind}.") from None
    st = [s for s in i["streams"] if s["codec_type"] == kind]
    if not st:
        raise HTTPException(422, f"“{name}” contains no {kind}.")
    d = {"seconds": round(float(i["format"].get("duration", 0)), 2), "codec": st[0]["codec_name"]}; d.update({"width": st[0]["width"], "height": st[0]["height"]} if kind == "video" else {"channels": st[0]["channels"]}); return d


def public(m: dict) -> dict:
    d = {k: m[k] for k in ("id", "kind", "name", "content_type", "size", "created", "meta", "key")}; d["meta"] = {k: v for k, v in d["meta"].items() if k != "poster"}; d["url"] = f"/api/media/{m['id']}/content"
    if m["meta"].get("poster"):
        d["poster"] = f"/api/media/{m['id']}/poster"
    return d


@api.get("/projects/{pid}/media")
def list_media(pid: str, kind: str | None = None, owner: str = Owner):
    project(pid, owner); return [public(m) for m in sorted(db().query("media", project=pid, **({"kind": kind} if kind else {})), key=lambda m: -m["created"])]


@api.post("/projects/{pid}/media", status_code=201)
def upload(pid: str, kind: str = Form(...), file: UploadFile = File(...), note: str = Form("", max_length=5000), owner: str = Owner):
    project(pid, owner); name = Path(file.filename or "upload").name; ext = Path(name).suffix.lower()
    if kind not in KINDS or ext not in KINDS[kind]:
        raise HTTPException(422, f"Choose a {', '.join(sorted(KINDS.get(kind, {'supported'})))} file.")
    cap = settings().max_upload_mb * 1024 * 1024
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as t:
        n = 0
        while b := file.file.read(1 << 20):
            n += len(b)
            if n > cap:
                t.close(); Path(t.name).unlink(); raise HTTPException(413, f"Files can be up to {settings().max_upload_mb} MB.")
            t.write(b)
    f = Path(t.name)
    try:
        info = verify(kind, f, name); m = PR.add_media(owner, pid, kind, f, name, mimetypes.guess_type(name)[0] or "application/octet-stream", role="upload", note=note, **info)
    finally:
        f.unlink(missing_ok=True)
    return public(m)


class UploadSession(BaseModel):
    kind: Literal["image", "audio", "video", "model"]; name: str = Field(min_length=1, max_length=200); size: int = Field(gt=0)


@api.post("/projects/{pid}/media/session")
def upload_session(pid: str, b: UploadSession, request: Request, owner: str = Owner):
    """Large files go straight from the browser to private storage (Cloud Run limits request size)."""
    project(pid, owner); name = Path(b.name).name; ext = Path(name).suffix.lower()
    if ext not in KINDS[b.kind]:
        raise HTTPException(422, f"Choose a {', '.join(sorted(KINDS[b.kind]))} file.")
    if b.size > settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Files can be up to {settings().max_upload_mb} MB.")
    mid = new_id("m"); key = f"projects/{pid}/incoming/{mid}{ext}"; ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"; url = blobs().upload_session(key, ctype, request.headers.get("origin"))
    if not url:
        return {"url": None}
    db().put("incoming", mid, {"id": mid, "owner": owner, "project": pid, "kind": b.kind, "name": name, "key": key, "content_type": ctype, "created": now()}); return {"url": url, "id": mid, "content_type": ctype}


@api.post("/uploads/{mid}/complete", status_code=201)
def upload_complete(mid: str, owner: str = Owner):
    u = db().get("incoming", mid)
    if not u or u["owner"] != owner:
        raise HTTPException(404, "That upload was not found.")
    if not blobs().exists(u["key"]) or blobs().size(u["key"]) > settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(422, "The upload did not arrive completely. Try again.")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / ("u" + Path(u["name"]).suffix.lower()); blobs().get(u["key"], f)
        try:
            info = verify(u["kind"], f, u["name"]); m = PR.add_media(owner, u["project"], u["kind"], f, u["name"], u["content_type"], role="upload", note="", **info)
        finally:
            blobs().delete(u["key"]); db().delete("incoming", mid)
    return public(m)


def media(mid: str, owner: str) -> dict:
    m = db().get("media", mid)
    if not m or m["owner"] != owner:
        raise HTTPException(404, "That file was not found.")
    return m


@api.get("/media/{mid}/content")
def content(mid: str, request: Request, download: bool = False, play: bool = False, owner: str = Owner):
    m = media(mid, owner)
    if play and m["meta"].get("proxy") and blobs().exists(m["meta"]["proxy"]):
        m = {**m, "key": m["meta"]["proxy"], "size": blobs().size(m["meta"]["proxy"]), "content_type": "video/mp4"}
    size = m["size"]; safe = re.sub(r"[^A-Za-z0-9 ._-]", "_", m["name"])
    if (u := blobs().signed_url(m["key"], safe)) and not request.headers.get("x-proxy"):
        return Response(status_code=307, headers={"Location": u})
    r = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", "")); a, z, code = 0, size - 1, 200
    if r and (r[1] or r[2]):
        a, z = (int(r[1]), min(int(r[2] or size - 1), size - 1)) if r[1] else (max(0, size - int(r[2])), size - 1); code = 206
        if a > z:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    h = {"Accept-Ranges": "bytes", "Content-Length": str(z - a + 1), "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{safe}"', "Cache-Control": "private, max-age=3600"}
    if code == 206:
        h["Content-Range"] = f"bytes {a}-{z}/{size}"
    return StreamingResponse(blobs().read_range(m["key"], a, z), code, h, m["content_type"])


@api.get("/media/{mid}/poster")
def poster(mid: str, owner: str = Owner):
    k = media(mid, owner)["meta"].get("poster")
    if not k or not blobs().exists(k):
        raise HTTPException(404, "No poster")
    return StreamingResponse(blobs().read_range(k, 0, blobs().size(k) - 1), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@api.get("/media/{mid}/vtt/{lang}")
def captions(mid: str, lang: str, owner: str = Owner):
    m = media(mid, owner); table(lang, S.LANGUAGES, "language"); k = f"projects/{m['project']}/jobs/{m['meta'].get('job', 'x')}/subs/{lang}.vtt"
    if not blobs().exists(k):
        raise HTTPException(404, "No captions")
    return Response(b"".join(blobs().read_range(k, 0, blobs().size(k) - 1)), media_type="text/vtt; charset=utf-8")


@api.delete("/media/{mid}", status_code=204)
def delete_media(mid: str, owner: str = Owner):
    m = media(mid, owner); p = PR.get(owner, m["project"]); used = [c["name"] for c in (p or {}).get("characters", []) if any(r.get("key") == m["key"] for r in c.get("references", []) + [x for x in (c.get("model"), c.get("photo")) if x])]
    if used:
        raise HTTPException(409, f"This file is used by {', '.join(used)}. Remove it from the character first.")
    if p and any(q["source"] == mid for q in p["sound"]["cues"]):
        raise HTTPException(409, "This sound is used in the mix. Remove the cue first.")
    if any(s.get("artwork") == m["key"] for s in (PR.load_json(f"projects/{m['project']}/storyboard.json") or {"scenes": []})["scenes"]):
        raise HTTPException(409, "This picture is a scene background. Change that scene first.")
    if m["kind"] == "video" and (at := [f"{s['index']}.{h['index']}" for s in (PR.load_json(f"projects/{m['project']}/storyboard.json") or {"scenes": []})["scenes"] for h in s["shots"] if (h.get("clip") or {}).get("media") == mid]):
        raise HTTPException(409, f"This clip is used in shot {', '.join(at)}. Remove it from the shot first.")
    db().delete("media", mid); blobs().delete(m["key"]); return Response(status_code=204)


# ---- jobs ---------------------------------------------------------------------------------------
class NewJob(BaseModel):
    kind: Literal["movie", "audio", "previews", "still", "portrait"]
    options: dict[str, Any] = {}


def view(j: dict, detail=False) -> dict:
    st = PL.STAGES[j["kind"]]; w = {"speech": 1, "shots": 12, "sound": 1.5, "subtitles": .3, "master": 3}; tot = sum(w.get(s, 1) for s in st); run = [t for t in db().query("tasks", job=j["id"], status="running")] if j["status"] == "running" else []
    p = sum(w.get(s, 1) * min(1, (j["done"].get(s, 0) + sum(t["progress"] for t in run if t["stage"] == s)) / j["total"][s]) if j["total"].get(s) else w.get(s, 1) * (j["status"] == "done" or (j["stage"] in st and st.index(s) < st.index(j["stage"]))) for s in st) / tot if j["stage"] != "done" else 1
    el = (j.get("finished") or now()) - j["started"]; d = {**j, "progress": round(p, 4), "stage_label": PL.LABELS.get(j["stage"], ""), "elapsed": round(el), "active": [{"stage": t["stage"], "ref": t["ref"], "progress": t["progress"], "attempt": t["attempt"], "worker": t.get("worker")} for t in run], "waiting_for_worker": j["status"] == "running" and not run}
    d["remaining"] = round(el / p * (1 - p)) if j["status"] == "running" and p > .04 else None
    if detail:
        d["tasks"] = [{k: t.get(k) for k in ("id", "stage", "ref", "status", "attempt", "progress", "error", "seconds")} for t in sorted(db().query("tasks", job=j["id"]), key=lambda t: t["id"])]
    return d


@api.post("/projects/{pid}/jobs", status_code=202)
def new_job(pid: str, b: NewJob, owner: str = Owner):
    p = project(pid, owner); o = dict(b.options)
    if b.kind == "portrait":
        if not any(c["id"] == o.get("character") for c in p["characters"]):
            raise HTTPException(422, "Choose a character.")
        o["count"] = max(1, min(4, int(o.get("count", 1))))
    if b.kind == "still":
        board = PR.load_json(f"projects/{pid}/storyboard.json") or {"scenes": []}
        if not any(h["id"] == o.get("shot") for s in board["scenes"] for h in s["shots"]):
            raise HTTPException(422, "Choose a shot to export.")
        if o.get("format", "png") not in ("png", "jpg"):
            raise HTTPException(422, "Stills can be PNG or JPEG.")
        o["companion"] = False
    try:
        return view(PL.submit(owner, p, b.kind, o))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@api.post("/projects/{pid}/estimate")
def estimate(pid: str, options: dict[str, Any], owner: str = Owner):
    p = PR.full(project(pid, owner))
    if not p["storyboard"]:
        raise HTTPException(409, "Create the storyboard first.")
    try:
        return PL.estimate(p, {**p["master"], **options}, p["storyboard"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@api.get("/projects/{pid}/jobs")
def jobs(pid: str, owner: str = Owner):
    project(pid, owner); return [view(j) for j in sorted(db().query("jobs", project=pid), key=lambda j: -j["created"])[:60]]


def job(jid, owner):
    j = db().get("jobs", jid)
    if not j or j["owner"] != owner:
        raise HTTPException(404, "That job was not found.")
    return j


@api.get("/jobs/{jid}")
def read_job(jid: str, details: bool = Query(False), owner: str = Owner):
    return view(job(jid, owner), details)


@api.post("/jobs/{jid}/cancel")
def cancel_job(jid: str, owner: str = Owner):
    j = job(jid, owner)
    if j["status"] != "running":
        raise HTTPException(409, "This job has already finished.")
    PL.cancel(j); return view(job(jid, owner))


@api.post("/jobs/{jid}/retry")
def retry_job(jid: str, owner: str = Owner):
    return view(PL.retry(job(jid, owner)))


# ---- voices and settings ---------------------------------------------------------------------------
class VoicePreview(BaseModel):
    voice: str = Field(max_length=60); text: str = Field(min_length=1, max_length=400); language: str = Field(max_length=5); emotion: str = "neutral"; speed: float = Field(1.0, ge=.6, le=1.6)


@api.post("/voices/preview")
def voice_preview(b: VoicePreview, owner: str = Owner):
    import soundfile as sf
    table(b.emotion, C.EMOTIONS, "emotion")
    try:
        x, sr = V.speak(lexicon.apply(b.text, (db().get("settings", owner) or {}).get("lexicon", []), b.language), b.voice, b.language, b.emotion, b.speed, PL.secret(owner, "sarvam"))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(422, str(e)) from None
    f = io.BytesIO(); sf.write(f, x, sr, format="WAV", subtype="PCM_16"); return Response(f.getvalue(), media_type="audio/wav")


class Word(BaseModel):
    word: str = Field(min_length=1, max_length=80); spoken: str = Field(min_length=1, max_length=160); language: str = "all"


class SettingsEdit(BaseModel):
    model_config = {"extra": "forbid"}
    lexicon: list[Word] | None = Field(None, max_length=2000); ai_provider: str | None = None; ai_endpoint: str | None = Field(None, max_length=300); ai_budget_usd: float | None = Field(None, ge=0, le=10000)


def settings_view(owner):
    d = db().get("settings", owner) or {}; return {"lexicon": d.get("lexicon", []), "ai_provider": d.get("ai_provider", "fal_ltx25_fast"), "ai_endpoint": d.get("ai_endpoint", ""), "ai_budget_usd": d.get("ai_budget_usd", settings().ai_budget_usd), "keys": {k: bool(PL.secret(owner, k)) for k in ("sarvam", "ai_video")}}


@api.get("/settings")
def get_settings(owner: str = Owner):
    return settings_view(owner)


def write_settings(owner, fn):
    def g(d):
        d = d or {"id": owner, "owner": owner, "secrets": {}}; fn(d); return d
    db().update("settings", owner, g)


@api.put("/settings")
def put_settings(b: SettingsEdit, owner: str = Owner):
    f = b.model_dump(exclude_none=True)
    if "ai_provider" in f:
        table(f["ai_provider"], ai.PROVIDERS, "provider")
    write_settings(owner, lambda d: d.update(f)); return settings_view(owner)


class Key(BaseModel):
    value: str = Field(min_length=8, max_length=400)


@api.put("/settings/keys/{name}")
def put_key(name: Literal["sarvam", "ai_video"], b: Key, owner: str = Owner):
    write_settings(owner, lambda d: d["secrets"].update({name: auth.seal(b.value.strip())})); return settings_view(owner)


@api.delete("/settings/keys/{name}")
def delete_key(name: Literal["sarvam", "ai_video"], owner: str = Owner):
    write_settings(owner, lambda d: d["secrets"].pop(name, None)); return settings_view(owner)


app.include_router(auth.router); app.include_router(api)
WEB = ROOT / "web" / "dist"


@app.get("/{path:path}", include_in_schema=False)
def web(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    f = (WEB / path).resolve()
    if path and f.is_file() and f.is_relative_to(WEB):
        return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"})
    if not (WEB / "index.html").exists():
        return JSONResponse({"detail": "The web app has not been built. Run: npm --prefix web ci && npm --prefix web run build"}, 503)
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

