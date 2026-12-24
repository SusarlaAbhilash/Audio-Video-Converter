"""Durable production pipeline.

A job moves through stages. Each stage is a set of small tasks in the database; a worker claims one
task at a time under a lease, writes its result to storage and marks it done exactly once. Finished
speech, shots and translations are cached by a hash of everything that influences them, so retries,
re-edits and new formats never repeat finished work.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import time
import zlib
from pathlib import Path

import numpy as np

from . import projects as PR
from .audio import mix as M
from .audio import score, synth
from .config import settings
from .engines import ai, blender3d, multiplane
from .master import media as MD
from .master import profile as P
from .master import subtitles as S
from .screenplay import catalog as C
from .speech import align, lexicon
from .speech import voices as V
from .store.blobs import blobs
from .store.db import db, new_id, now, patch

STAGES = {"movie": ["speech", "shots", "sound", "subtitles", "master"], "audio": ["speech", "voice_track"], "previews": ["preview"], "still": ["still"], "portrait": ["portrait"]}
LABELS = {"speech": "Recording voices", "shots": "Rendering shots", "sound": "Mixing sound", "subtitles": "Preparing subtitles", "master": "Mastering", "voice_track": "Assembling the voice track", "preview": "Drawing storyboard frames", "still": "Rendering picture", "portrait": "Rendering portraits"}
POOL = {"shots": "render", "preview": "render", "still": "render", "portrait": "render"}
LOG = logging.getLogger("studiovoice.pipeline")


class Refused(ValueError):
    """The request cannot start; the message tells the owner what to change."""


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]


def secret(owner: str, name: str) -> str:
    from .api.auth import unseal
    d = db().get("settings", owner) or {}
    return unseal(d["secrets"][name]) if name in d.get("secrets", {}) else ""


def owner_settings(owner):
    return {k: v for k, v in (db().get("settings", owner) or {}).items() if k != "secrets"}


# ---- planning ------------------------------------------------------------------------------
def timeline(board: dict, edit: dict) -> list[tuple[dict, dict]]:
    """(scene, shot) pairs in cut order; disabled shots are left out."""
    pairs = [(s, h) for s in board["scenes"] for h in s["shots"]]
    if edit.get("order"):
        rank = {i: n for n, i in enumerate(edit["order"])}; pos = {h["id"]: n for n, (_, h) in enumerate(pairs)}
        pairs.sort(key=lambda x: (rank.get(x[1]["id"], 10 ** 6 + pos[x[1]["id"]])))
    return [(s, h) for s, h in pairs if not h.get("disabled")]


def voice_of(project: dict, speaker: str, lang: str, sarvam: bool) -> str:
    ch = next((c for c in project["characters"] if c["name"] == speaker), None)
    if ch and ch.get("voices", {}).get(lang):
        return ch["voices"][lang]
    i = next((n for n, c in enumerate(project["characters"]) if c["name"] == speaker), 7)
    return V.default_voice(ch["gender"] if ch else "male", lang, i, ch["age"] if ch else 45, sarvam)


def speech_key(project, d, lex, sarvam):
    vid = voice_of(project, d["speaker"], d["language"], sarvam); text = lexicon.apply(d["text"], lex, d["language"])
    ch = next((c for c in project["characters"] if c["name"] == d["speaker"]), {})
    return digest("speech5", text, vid, d["language"], d["emotion"], ch.get("speech_speed", 1.0)), vid, text


def estimate(project: dict, options: dict, board: dict) -> dict:
    """Time and money before anything starts, calibrated from this server's own finished renders."""
    prof = P.normalize(options); look = options.get("look", "realistic"); st = db().get("stats", "render") or {}; rate = st.get(look) or {"realistic": 1.75, "2d": 1.4, "artwork": .45, "ai": 0}[look]
    secs = sum(h["seconds"] for _, h in timeline(board, project["edit"])); total = 0.0
    for o in prof["outputs"]:
        w, h = P.render_size(prof, o); spp = P.samples(prof, look) if look in ("realistic", "2d") else 1; total += secs * prof["fps"] * (w * h / 1e6 * (spp + 1.5) * rate + (.35 if look != "artwork" else .02)) / (2 if look == "2d" else 1)
    usd = 0.0
    if look == "ai":
        total = secs * 9; prov = owner_settings(project["owner"]).get("ai_provider", "fal_ltx25_fast")
        for _, h in timeline(board, project["edit"]):
            try:
                usd += ai.cost(h["seconds"], prof["outputs"][0]["height"], prov) * len(prof["outputs"])
            except V.ProviderError:
                pass
    return {"film_seconds": round(secs, 1), "render_seconds": round(total + secs * .8), "usd": round(usd, 2), "calibrated": bool(st.get(look)), "shots": len(timeline(board, project["edit"])), "outputs": prof["outputs"]}


def submit(owner: str, project: dict, kind: str, options: dict) -> dict:
    full = PR.full(project); board = full["storyboard"]
    if db().query("jobs", owner=owner, project=project["id"], kind=kind, status="running") and kind in ("movie", "previews"):
        raise Refused("One of these is already running for this film. Wait for it or cancel it first.")
    if not board or not board["scenes"]:
        if kind != "portrait":
            raise Refused("Create the storyboard first.")
    prof = P.normalize({**full["master"], **options}) if kind in ("movie", "still") else {}
    look = options.get("look") or full["master"].get("look", "realistic")
    sarvam = bool(secret(owner, "sarvam")); cfg = owner_settings(owner)
    clips = timeline(board, full["edit"]) if board else []
    subs = list(dict.fromkeys(options.get("subtitles", full["master"].get("subtitles", [])))) if kind == "movie" else []
    if kind in ("movie", "audio"):
        for _, h in clips:
            for d in h["dialogue"]:
                vid = voice_of(full, d["speaker"], d["language"], sarvam); v = V.get(vid)
                if d["language"] not in v["languages"]:
                    raise Refused(f"{d['speaker']} speaks {d['language'].upper()} but the assigned voice “{v['name']}” cannot. Pick another voice on the Cast page.")
                if v["engine"] == "sarvam" and not sarvam:
                    raise Refused(f"{d['speaker']} uses a Sarvam voice. Add your Sarvam API key in Settings or choose a built-in voice.")
                if v["engine"] == "kokoro" and not V.Kokoro.directory():
                    raise Refused("The built-in voices are not installed on this server. Run tools/fetch_models.py.")
    if kind == "movie":
        if not clips:
            raise Refused("Every shot is switched off in the edit.")
        if look == "artwork" and any(not s.get("artwork") for s, _ in clips):
            bad = next(s for s, _ in clips if not s.get("artwork")); raise Refused(f"Scene {bad['index']} has no background artwork. Upload it on the storyboard, or choose the 3D or 2D look.")
        if look == "ai":
            prov = cfg.get("ai_provider", "fal_ltx25_fast"); cap = float(cfg.get("ai_budget_usd", settings().ai_budget_usd))
            if not secret(owner, "ai_video"):
                raise Refused("AI Cinema needs a video provider key. Add it in Settings.")
            if any(a in ("9:16", "1:1") for a in prof["aspects"]):
                raise Refused("AI Cinema makes 16:9, 1.90, 2.39 and 1.43 pictures. Use the 3D or 2D look for vertical and square films.")
            need = 0.0
            for _, h in clips:
                try:
                    need += ai.cost(h["seconds"], prof["outputs"][0]["height"], prov) * len(prof["outputs"])
                except V.ProviderError as e:
                    raise Refused(str(e)) from None
            spent = (db().get("usage", owner + time.strftime("-%Y-%m")) or {}).get("ai_usd", 0)
            if spent + need > cap:
                raise Refused(f"This film needs about ${need:.2f} of AI video, but only ${max(0, cap - spent):.2f} of your ${cap:.2f} monthly limit is left. Raise the limit in Settings.")
        for l in subs:
            if l not in S.LANGUAGES:
                raise Refused(f"Unknown subtitle language “{l}”.")
            missing = [d for _, h in clips for d in h["dialogue"] if d["language"] != l and not full["translations"].get(l, {}).get(d["text"])]
            if missing and not sarvam:
                raise Refused(f"{S.LANGUAGES[l][0]} subtitles need {len(missing)} translated line{'s' if len(missing) > 1 else ''}. Add your Sarvam API key in Settings, type them on the Subtitles page, or untick {S.LANGUAGES[l][0]}.")
    jid = new_id("j")
    snap = {"id": full["id"], "owner": owner, "name": full["name"], "characters": full["characters"], "edit": full["edit"], "sound": full["sound"], "translations": full["translations"], "storyboard": board, "options": {**options, "look": look, "subtitles": subs}, "profile": prof, "lexicon": (db().get("settings", owner) or {}).get("lexicon", []), "sarvam": sarvam, "ai_provider": cfg.get("ai_provider", "fal_ltx25_fast"), "ai_endpoint": cfg.get("ai_endpoint", "")}
    PR.save_json(f"projects/{full['id']}/jobs/{jid}/snapshot.json", snap)
    est = estimate(full, {**full["master"], **options, "look": look}, board) if kind == "movie" else {}
    job = {"id": jid, "owner": owner, "project": full["id"], "kind": kind, "status": "running", "stage": None, "created": now(), "updated": now(), "started": now(), "done": {}, "total": {}, "failed": 0, "error": None, "outputs": [], "profile": prof, "look": look, "estimate": est, "title": options.get("title") or full["name"], "events": []}
    db().put("jobs", jid, job); start_stage(job, STAGES[kind][0], snap); wake_worker(); return db().get("jobs", jid)


def wake_worker(client=None) -> bool:
    """Start the on-demand Cloud Run worker job, unless one is alive or was started moments ago."""
    name = os.environ.get("STUDIOVOICE_WORKER_JOB", "")
    if not name or any(w["seen"] > now() - 60 for w in db().query("workers")):
        return False
    mine = []

    def fn(d):
        if d and d.get("at", 0) > now() - 180:
            return None
        mine.append(1); return {"id": "wake", "at": now()}
    db().update("stats", "wake", fn)
    if not mine:
        return False
    try:
        if client is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession
            client = AuthorizedSession(google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])[0])
        r = client.post(f"https://run.googleapis.com/v2/{name}:run", json={}, timeout=20)
        if r.status_code < 300:
            return True
        LOG.error("worker job did not start: HTTP %s", r.status_code)
    except Exception:
        LOG.exception("worker job did not start")
    db().delete("stats", "wake"); return False                # the job stays queued and the UI says so


def snapshot(job) -> dict:
    return PR.load_json(f"projects/{job['project']}/jobs/{job['id']}/snapshot.json")


def start_stage(job: dict, stage: str, snap: dict | None = None):
    snap = snap or snapshot(job); clips = timeline(snap["storyboard"], snap["edit"]) if snap.get("storyboard") else []; o = snap["options"]
    if stage == "speech":
        refs = [{"line": d["id"]} for _, h in clips for d in h["dialogue"] if job["kind"] == "movie" or o.get("narration", True) or d["speaker"] != "NARRATOR"]
    elif stage == "shots":
        plan(job, snap); refs = [{"shot": h["id"], "aspect": a["aspect"]} for a in snap["profile"]["outputs"] for _, h in clips]
    elif stage == "sound":
        refs = [{"run": n} for n in range(len(PR.load_json(f"projects/{job['project']}/jobs/{job['id']}/plan.json")["runs"]))]
    elif stage == "subtitles":
        refs = [{"language": l} for l in o["subtitles"]]
    elif stage == "master":
        refs = [{"aspect": a["aspect"]} for a in snap["profile"]["outputs"]]
    elif stage == "preview":
        want = set(o.get("shots") or []); refs = [{"shot": h["id"]} for _, h in clips if not want or h["id"] in want]
    elif stage == "portrait":
        refs = [{"variant": n} for n in range(int(o.get("count", 1)))]
    else:
        refs = [{}]
    if not refs:
        return advance(job["id"], stage)
    patch("jobs", job["id"], **{"stage": stage, "total": {**job["total"], stage: len(refs)}, "stage_started": now()})
    for n, r in enumerate(refs):
        tid = f"{job['id']}-{stage}-{n:05d}"
        pool = "ai" if stage == "shots" and o["look"] == "ai" else POOL.get(stage, "cpu")
        db().create("tasks", tid, {"id": tid, "job": job["id"], "project": job["project"], "stage": stage, "pool": pool, "ref": r, "status": "queued", "attempt": 0, "created": now() + n / 1000, "progress": 0})


def advance(jid: str, stage: str):
    job = db().get("jobs", jid); order = STAGES[job["kind"]]; i = order.index(stage)
    if i + 1 < len(order):
        start_stage(job, order[i + 1])
    else:
        patch("jobs", jid, status="done", stage="done", finished=now())


def plan(job: dict, snap: dict):
    """Lock the cut: exact frame counts from the real performances, then absolute times for everything."""
    fps = snap["profile"]["fps"]; clips = timeline(snap["storyboard"], snap["edit"]); trims = snap["edit"].get("trims") or {}; ds = float(snap["edit"].get("dissolve_seconds", .8)); pause = snap["sound"].get("pause_ms", 350) / 1000
    out, cur = [], 0; titles = []
    if snap["edit"].get("opening_title"):
        n = int(3.6 * fps); titles.append({"kind": "opening", "start": 0, "frames": n}); cur = n
    for k, (s, h) in enumerate(clips):
        at, lines = (.22 if h["dialogue"] else 0), {}
        for d in h["dialogue"]:
            c = db().get("cache", speech_key(snap, d, snap["lexicon"], snap["sarvam"])[0]); lines[d["id"]] = {"at": round(at, 3), "seconds": c["seconds"]}; at += c["seconds"] + pause
        natural = at - (pause if h["dialogue"] else 0) + (.38 if h["dialogue"] else 0)
        secs = max(natural, h["seconds"] if (h.get("locked_seconds") or not h["dialogue"]) else 0); secs = max(.8, secs)
        full = int(math.ceil(secs * fps)); a, z = (trims.get(h["id"]) or [0, 0]); ia = min(int(a * fps), full - 6); oa = max(ia + 6, full - int(z * fps))
        dis = 0
        if k and (h.get("transition") == "dissolve" or clips[k - 1][1].get("transition_out") == "dissolve"):
            dis = min(int(ds * fps), (oa - ia) // 3, (out[-1]["out"] - out[-1]["in"]) // 3)
        start = cur - dis; out.append({"shot": h["id"], "scene": s["id"], "frames": full, "in": ia, "out": oa, "start": start, "dissolve": dis, "lines": lines, "fade_in": int(.7 * fps) if h.get("transition") == "fade_in" else 0, "fade_out": int(.9 * fps) if h.get("transition_out") in ("fade_out", "black") or (k == len(clips) - 1) else 0})
        cur = start + oa - ia
    if snap["edit"].get("end_card"):
        n = int(3.6 * fps); titles.append({"kind": "end", "start": cur, "frames": n}); cur += n
    runs = []
    for n, c in enumerate(out):
        if not runs or out[runs[-1][-1]]["scene"] != c["scene"] or len(runs[-1]) >= 60:
            runs.append([])
        runs[-1].append(n)
    PR.save_json(f"projects/{job['project']}/jobs/{job['id']}/plan.json", {"fps": fps, "clips": out, "runs": runs, "titles": titles, "frames": cur}); patch("jobs", job["id"], film_seconds=round(cur / fps, 2))


# ---- queue ---------------------------------------------------------------------------------
def claim(worker: str, pools: tuple) -> dict | None:
    t = now()
    for pool in pools:
        cands = sorted(db().query("tasks", status="queued", pool=pool, limit=60), key=lambda d: (d["stage"] not in ("still", "preview", "portrait"), d["created"]))
        cands += [d for d in db().query("tasks", status="running", pool=pool, limit=60) if d.get("lease", 0) < t]
        for c in cands:
            if c.get("not_before", 0) > t:
                continue
            got = []

            def take(d):
                if d and (d["status"] == "queued" or (d["status"] == "running" and d.get("lease", 0) < now())):
                    d.update(status="running", worker=worker, lease=now() + settings().lease_seconds, attempt=d["attempt"] + 1, started=now()); got.append(1); return d
                return None
            d = db().update("tasks", c["id"], take)
            if got:
                return d
    return None


def beat(task: dict, worker: str, progress=None) -> bool:
    """Extend the lease. False means the job was cancelled or the task was taken over."""
    ok = []

    def fn(d):
        if d and d["status"] == "running" and d.get("worker") == worker:
            d["lease"] = now() + settings().lease_seconds; ok.append(1)
            if progress is not None:
                d["progress"] = round(progress, 3)
            return d
        return None
    db().update("tasks", task["id"], fn); j = db().get("jobs", task["job"])
    return bool(ok) and bool(j) and j["status"] == "running"


def finish(task: dict, worker: str, seconds: float):
    won = []

    def fn(d):
        if d and d["status"] == "running" and d.get("worker") == worker:
            d.update(status="done", progress=1, seconds=round(seconds, 2), finished=now()); won.append(1); return d
        return None
    db().update("tasks", task["id"], fn)
    if not won:
        return                                              # someone else finished it: never count twice
    last = []

    def count(j):
        j["done"][task["stage"]] = j["done"].get(task["stage"], 0) + 1; j["updated"] = now()
        if j["done"][task["stage"]] == j["total"][task["stage"]] and j["status"] == "running":
            last.append(1)
        return j
    db().update("jobs", task["job"], count)
    if last:
        advance(task["job"], task["stage"])


def fail(task: dict, worker: str, err: BaseException):
    permanent = isinstance(err, (Refused, ValueError)) or getattr(err, "retryable", True) is False; msg = str(err) if isinstance(err, (Refused, ValueError, V.ProviderError, blender3d.RenderError, MD.MediaError, FileNotFoundError)) else f"Internal error in “{LABELS.get(task['stage'], task['stage'])}” ({type(err).__name__}). See the worker log."
    again = not permanent and task["attempt"] < settings().max_attempts; hit = []

    def fn(d):
        if d and d["status"] == "running" and d.get("worker") == worker:
            d.update(status="queued" if again else "failed", error=msg[:600], not_before=now() + 5 * 3 ** d["attempt"] if again else 0); hit.append(1); return d
        return None
    db().update("tasks", task["id"], fn)
    if hit and not again:
        def job(j):
            j.update(status="failed", error=msg[:600], failed=j.get("failed", 0) + 1, updated=now()); return j
        db().update("jobs", task["job"], job)


def cancel(job: dict):
    patch("jobs", job["id"], status="cancelled", finished=now())
    for t in db().query("tasks", job=job["id"]):
        if t["status"] == "queued":
            patch("tasks", t["id"], status="cancelled")


def retry(job: dict) -> dict:
    """Resume a failed or cancelled job; completed tasks and cached shots are kept."""
    if job["status"] not in ("failed", "cancelled"):
        raise Refused("Only failed or cancelled jobs can be retried.")
    n = 0; patch("jobs", job["id"], status="running", error=None, finished=None)
    for t in db().query("tasks", job=job["id"]):
        if t["status"] in ("failed", "cancelled", "running"):
            patch("tasks", t["id"], status="queued", attempt=0, error=None, not_before=0, worker=None); n += 1
    if not n:                                               # stopped between two stages
        advance(job["id"], job["stage"]) if job["stage"] else start_stage(job, STAGES[job["kind"]][0])
    wake_worker()
    return db().get("jobs", job["id"])


# ---- task bodies ---------------------------------------------------------------------------
class Ctx:
    def __init__(self, task, worker, work: Path, stop):
        self.task, self.worker, self.work, self.stop = task, worker, work, stop; self.job = db().get("jobs", task["job"]); self.snap = snapshot(self.job); self._last = 0.0; self._ok = True

    def progress(self, a, b):
        if time.time() - self._last > 4:
            self._last = time.time(); self._ok = beat(self.task, self.worker, a / max(1, b))

    def cancelled(self):
        if self.stop.is_set():
            return True
        if time.time() - self._last > 8:
            self._last = time.time(); self._ok = beat(self.task, self.worker)
        return not self._ok

    def fetch(self, key) -> Path:
        p = self.work / ("asset-" + key.replace("/", "_"))
        if not p.exists():
            blobs().get(key, p)
        return p

    def jobkey(self, name):
        return f"projects/{self.job['project']}/jobs/{self.job['id']}/{name}"

    def shot(self, sid):
        return next((s, h) for s in self.snap["storyboard"]["scenes"] for h in s["shots"] if h["id"] == sid)


def do_speech(c: Ctx):
    d = next(d for s in c.snap["storyboard"]["scenes"] for h in s["shots"] for d in h["dialogue"] if d["id"] == c.task["ref"]["line"]); speak_line(c.snap, d, c.work, secret(c.job["owner"], "sarvam"))


def speak_line(snap, d, work: Path, key: str) -> dict:
    import soundfile as sf
    k, vid, text = speech_key(snap, d, snap["lexicon"], snap["sarvam"]); hit = db().get("cache", k)
    if hit and blobs().exists(hit["key"]):
        return hit
    ch = next((x for x in snap["characters"] if x["name"] == d["speaker"]), {})
    x, sr = V.speak(text, vid, d["language"], d["emotion"], float(ch.get("speech_speed", 1.0)), key)
    vis = align.visemes(x, sr, text, d["language"]); f = work / f"{k}.flac"; sf.write(f, M.resample(x, sr), M.SR, subtype="PCM_24"); blobs().put(f"cache/speech/{k}.flac", f)
    return db().put("cache", k, {"id": k, "kind": "speech", "key": f"cache/speech/{k}.flac", "seconds": round(len(x) / sr, 3), "visemes": vis, "voice": vid, "created": now()})


def line_map(snap, clip, shot):
    out = {}
    for d in shot["dialogue"]:
        e = db().get("cache", speech_key(snap, d, snap["lexicon"], snap["sarvam"])[0]); out[d["id"]] = {"at": clip["lines"][d["id"]]["at"], "visemes": e["visemes"]}
    return out


def with_figures(spec, snap, scene):
    spec["artwork_key"] = scene["artwork"]; ch = {x["name"]: x for x in snap["characters"]}
    for x in spec["cast"]:
        own = [r for r in ch[x["name"]].get("references", []) if ((db().get("media", r.get("media") or "-") or {}).get("meta") or {}).get("role") == "upload"]       # casting portraits are not figures
        ref = next((r for r in own if r.get("canonical")), None) or next(iter(own), None)
        if ref:
            x["figure_key"] = ref["key"]
    return spec


def artwork_frames(spec, folder, resolve, on_frame=lambda a, b: None, cancelled=lambda: False) -> int:
    """2.5D: act the built-in cast on a transparent layer, then film the artwork, the cast and any uploaded figures."""
    acted = [x for x in spec["cast"] if not x.get("figure_key")]; flat = {**spec, "cast": [x for x in spec["cast"] if x.get("figure_key")]}
    if acted:
        layer = {k: v for k, v in spec.items() if k != "artwork_key"}; names = [x["name"] for x in acted]
        layer.update(cast=acted, cutout=True, shot={**spec["shot"], "cast": names, **{k: spec["shot"].get(k) if spec["shot"].get(k) in names else None for k in ("subject", "over")}}); layer["shot"] = {k: v for k, v in layer["shot"].items() if v is not None}
        flat["actors_dir"] = str(folder / "actors"); blender3d.render(layer, folder / "actors", resolve, on_frame, cancelled)
    return multiplane.frames(flat, folder, resolve, on_frame, cancelled)


def do_shots(c: Ctx):
    snap, o = c.snap, c.snap["options"]; look = o["look"]; scene, shot = c.shot(c.task["ref"]["shot"]); plan_ = PR.load_json(c.jobkey("plan.json")); clip = next(x for x in plan_["clips"] if x["shot"] == shot["id"]); prof = snap["profile"]; out = next(x for x in prof["outputs"] if x["aspect"] == c.task["ref"]["aspect"]); fps = prof["fps"]; w, h = P.render_size(prof, out); lines = line_map(snap, clip, shot); secs = clip["frames"] / fps
    kind = shot.get("engine") or look
    if kind == "ai":
        return ai_shot(c, scene, shot, clip, out, lines, secs)
    spec = blender3d.build_spec(snap, scene, shot, "2d" if kind == "2d" else "realistic", w, h, out["aspect"], fps, P.samples(prof, kind), secs, lines); ver = blender3d.VERSION
    if kind == "artwork":
        spec = with_figures(spec, snap, scene); ver = f"{multiplane.VERSION}.{blender3d.VERSION}"
    key = digest("shot", kind, ver, spec); rec = f"cache/shots/{key}.mp4"
    if not (db().get("cache", key) and blobs().exists(rec)):
        folder = settings().data_dir / "work" / "shots" / key; t = time.time(); before = len(list(folder.glob("f*.png"))) if folder.exists() else 0
        n = (artwork_frames if kind == "artwork" else blender3d.render)(spec, folder, c.fetch, c.progress, c.cancelled); took = time.time() - t
        f = c.work / "shot.mp4"; MD.frames_to_mezzanine(folder, fps, f, n); blobs().put(rec, f); db().put("cache", key, {"id": key, "kind": "shot", "key": rec, "fps": fps, "frames": n, "native": True, "seconds": round(took, 1), "created": now()}); shutil.rmtree(folder, ignore_errors=True)
        if n - before > 20:
            calibrate(look, took / (n - before), w * h / 1e6, spec["samples"] if kind != "artwork" else 1)
    patch("tasks", c.task["id"], result=key)


def calibrate(look, per_frame, mp, spp):
    r = max(.02, per_frame - .2) / (mp * (spp + 1.5)) * (2 if look == "2d" else 1)

    def fn(d):
        d = d or {"id": "render"}; d[look] = round(.7 * d[look] + .3 * r, 4) if d.get(look) else round(r, 4); return d
    db().update("stats", "render", fn)


def ai_shot(c, scene, shot, clip, out, lines, secs):
    snap, prof = c.snap, c.snap["profile"]; prov = snap["ai_provider"]; res = ai.tier(out["height"], prov); text = ai.prompt(snap, scene, shot)
    spec = blender3d.build_spec(snap, scene, shot, "realistic", P.even(res * 16 / 9), res, "16:9", prof["fps"], 48, secs, {}); spec["contain"] = P.ASPECTS[out["aspect"]][1]; spec["frames"] = [1]
    key = digest("ai", ai.VERSION, prov, spec, text); rec = f"cache/shots/{key}.mp4"
    if not (db().get("cache", key) and blobs().exists(rec)):
        folder = c.work / "keyframe"; blender3d.render(spec, folder, c.fetch, c.progress, c.cancelled); jpg = c.work / "key.jpg"; MD.run([*MD.FF, "-i", folder / "f000001.png", "-q:v", "2", jpg])
        f = c.work / "ai.mp4"; info = ai.generate(prov, secret(c.job["owner"], "ai_video"), snap.get("ai_endpoint", ""), jpg, text, secs, out["height"], prof["fps"], shot["move"], f, c.cancelled)

        def spend(d):
            d = d or {"id": c.job["owner"] + time.strftime("-%Y-%m")}; d["ai_usd"] = round(d.get("ai_usd", 0) + info["usd"], 3); return d
        db().update("usage", c.job["owner"] + time.strftime("-%Y-%m"), spend); blobs().put(rec, f); v = next(s for s in MD.probe(f)["streams"] if s["codec_type"] == "video"); a, b = map(int, v["avg_frame_rate"].split("/"))
        db().put("cache", key, {"id": key, "kind": "shot", "key": rec, "fps": round(a / b, 4), "native": False, "crop": True, "info": info, "created": now()})
    patch("tasks", c.task["id"], result=key)


def do_sound(c: Ctx):
    """One continuous stretch of a scene: dialogue, effects and music stems in 5.1."""
    import soundfile as sf
    snap = c.snap; plan_ = PR.load_json(c.jobkey("plan.json")); fps = plan_["fps"]; idx = plan_["runs"][c.task["ref"]["run"]]; clips = [plan_["clips"][i] for i in idx]; t0 = clips[0]["start"] / fps; end = (clips[-1]["start"] + clips[-1]["out"] - clips[-1]["in"]) / fps; tail = 1.6; n = int(round((end - t0 + tail) * M.SR)); scene = c.shot(clips[0]["shot"])[0]; so = snap["sound"]; loc = C.LOCATIONS[scene["location"]]; amb_kind = loc[2]
    D, E, U = (np.zeros((n, 6), np.float32) for _ in range(3)); spans, seed = [], zlib.crc32(scene["id"].encode())
    vo = np.zeros((n, 6), np.float32)
    for cl in clips:
        _, h = c.shot(cl["shot"])
        for d in h["dialogue"]:
            e = db().get("cache", speech_key(snap, d, snap["lexicon"], snap["sarvam"])[0]); x, _ = sf.read(c.fetch(e["key"]), dtype="float32"); at = cl["start"] / fps - t0 + cl["lines"][d["id"]]["at"] - cl["in"] / fps
            if at < 0:
                x = x[int(-at * M.SR):]; at = 0
            names = [q for q in h["cast"]]; off = 0
            if h["size"] in ("wide", "full", "medium_full") and d["speaker"] in names and len(names) > 1:
                off = (names.index(d["speaker"]) / (len(names) - 1) - .5) * 26
            phone = d.get("extension") == "PHONE"
            if phone:
                x = synth._bp(x, 350, 3300) * 1.3
            M.place(vo if d.get("extension") == "V.O." or d["speaker"] == "NARRATOR" else D, x, at, so.get("dialogue_gain", 0), off); spans.append([at + t0, at + t0 + len(x) / M.SR])
    D = M.room_sound(D, amb_kind, seed % 1000) + vo; c.progress(1, 4)
    if so.get("ambience", True) and amb_kind != "none":
        A = synth.ambience(amb_kind, scene["time"], scene.get("weather", ""), (n / M.SR), seed); lv = M.loudness(M.blocks(A)); want = (-41 if loc[1] else -33) + (6 if scene.get("weather") == "rain" and not loc[1] else 0) + so.get("ambience_gain", 0)
        A *= 10 ** ((want - lv) / 20) if lv > -69 else 0; f = int(.35 * M.SR); r = np.ones(n, np.float32); r[:f] = np.linspace(0, 1, f) ** .5; z = int(tail * M.SR); r[-z:] = np.linspace(1, 0, z) ** 1.2; A *= r[:, None]; E[:, M.L] += A[:, 0]; E[:, M.R] += A[:, 1]; E[:, M.LS] += A[:, 2]; E[:, M.RS] += A[:, 3]; del A
    if so.get("foley", True):
        rng = np.random.default_rng(seed); surf = "wet" if scene.get("weather") == "rain" and not loc[1] else {"village": "earth", "field": "earth", "forest": "earth", "park": "earth", "beach": "soft"}.get(scene["location"], "hard")
        for cl in clips:
            _, h = c.shot(cl["shot"]); base = cl["start"] / fps - t0; dur = (cl["out"] - cl["in"]) / fps
            for who, a in h["acts"].items():
                if who not in h["cast"]:
                    continue
                cp = a.get("clip", "idle"); step = {"run": .33, "walk_brisk": .47, "walk": .54, "walk_slow": .66, "walk_sad": .72, "walk_scared": .62}.get(cp)
                gain = {"wide": -9, "establishing": -14, "full": -4}.get(h["size"], -6) + so.get("foley_gain", 0)
                if step:
                    for q in np.arange(.12, dur, step):
                        M.place(E, synth.footstep(rng, surf, 1.3 if cp == "run" else 1), base + q + rng.normal(0, .012), gain, rng.uniform(-12, 12))
                elif h["size"] not in ("wide", "establishing"):
                    for q in np.arange(rng.uniform(.2, 1), dur, rng.uniform(1.3, 2.6)):
                        M.place(E, synth.cloth(rng), base + q, gain + 4)
        if scene.get("weather") == "rain" and scene["mood"] in ("tense", "sad", "action", "mystery", "neutral"):
            M.place(E, synth.thunder(rng), min(1.2, (end - t0) * .3), -9, -70, 60, lfe=-6)
    for q in so.get("cues") or []:
        a = float(q["start"]); hit = a - t0;
        if not (t0 <= a < end):
            continue
        if q["source"].startswith("builtin:"):
            x = synth.EFFECTS[q["source"][8:]][1](np.random.default_rng(seed + int(a * 100)))
        else:
            m = db().get("media", q["source"])
            if not m or m["owner"] != c.job["owner"]:
                raise ValueError(f"The sound “{q.get('name', 'cue')}” is no longer in the library. Remove the cue or upload it again.")
            wavf = c.work / f"cue{a}.wav"; MD.run([*MD.FF, "-i", c.fetch(m["key"]), "-ar", "48000", "-ac", "2" if q.get("bus") == "music" else "1", "-t", str(max(.1, float(q.get("duration") or 600))), wavf]); x, _ = sf.read(wavf, dtype="float32")
        if q.get("duration"):
            x = x[: int(float(q["duration"]) * M.SR)]
        M.place(U if q.get("bus") == "music" else E, x, hit, float(q.get("gain", 0)), float(q.get("azimuth", 0)), q.get("azimuth_to"), float(q.get("lfe") or 0))
    c.progress(2, 4); mood = so.get("scene_music", {}).get(scene["id"]) or scene.get("music") or scene.get("mood", "neutral")
    if so.get("music", True) and mood != "none" and end - t0 > 3:
        x = score.compose(mood, end - t0 + min(1.2, tail), seed % 100000).astype(np.float32); lv = M.loudness(M.blocks(x)); x *= 10 ** ((-25 + so.get("music_gain", 0) - lv) / 20); M.place(U, x, 0); lo = synth._lp(x.mean(1), 90) * .5; U[:len(lo), M.LFE] += lo[: n]; amb = np.roll(x, int(.021 * M.SR), 0) * .30; U[:len(amb), M.LS] += amb[: n, 0]; U[:len(amb), M.RS] += amb[: n, 1]
        U = M.duck(U, D)
    for nm, b in (("dialogue", D), ("music", U), ("effects", E)):
        f = c.work / f"{nm}.wav"; sf.write(f, b, M.SR, subtype="FLOAT"); blobs().put(c.jobkey(f"sound/{c.task['ref']['run']:04d}-{nm}.wav"), f)
    PR.save_json(c.jobkey(f"sound/{c.task['ref']['run']:04d}.json"), {"start": t0, "spans": spans})


def do_subtitles(c: Ctx):
    snap = c.snap; lang = c.task["ref"]["language"]; plan_ = PR.load_json(c.jobkey("plan.json")); fps = plan_["fps"]; lines = []
    for cl in plan_["clips"]:
        _, h = c.shot(cl["shot"]); a0 = cl["start"] / fps; z = a0 + (cl["out"] - cl["in"]) / fps
        for d in h["dialogue"]:
            a = a0 + cl["lines"][d["id"]]["at"] - cl["in"] / fps; b = a + cl["lines"][d["id"]]["seconds"]
            if b > a0 + .1 and a < z:
                lines.append({**d, "start": max(a, a0), "end": b})
    own = snap["translations"].get(lang, {}); get = lambda t, s, g: own.get(t) or (db().get("cache", digest("tr", t, s, g)) or {}).get("text"); put = lambda t, s, g, r: db().put("cache", digest("tr", t, s, g), {"id": digest("tr", t, s, g), "kind": "translation", "text": r, "created": now()})
    texts = S.translate([l["text"] for l in lines], [l["language"] for l in lines], lang, secret(c.job["owner"], "sarvam"), get, put); cues = S.cues(lines, {l["id"]: t for l, t in zip(lines, texts)}, plan_["frames"] / fps)
    f = c.work / "s.srt"; f.write_text(S.srt(cues), encoding="utf-8"); blobs().put(c.jobkey(f"subs/{lang}.srt"), f); f.write_text(S.vtt(cues), encoding="utf-8"); blobs().put(c.jobkey(f"subs/{lang}.vtt"), f); PR.save_json(c.jobkey(f"subs/{lang}.json"), cues)


def build_audio(c: Ctx, plan_) -> dict:
    """Join scene stems on the movie clock, set loudness, protect peaks, fold down to stereo."""
    import soundfile as sf
    prof = c.snap["profile"]; target, ceil, mode = M.TARGETS[prof["loudness"]]; total = int(round(plan_["frames"] / plan_["fps"] * M.SR)); names = ("dialogue", "music", "effects"); files = {k: c.work / f"full-{k}.f32" for k in names}; mm = {k: np.memmap(files[k], np.float32, "w+", shape=(total, 6)) for k in names}; spans = []
    for r in range(len(plan_["runs"])):
        info = PR.load_json(c.jobkey(f"sound/{r:04d}.json")); spans += info["spans"]; s = int(round(info["start"] * M.SR))
        for k in names:
            x, _ = sf.read(c.fetch(c.jobkey(f"sound/{r:04d}-{k}.wav")), dtype="float32"); m = min(len(x), total - s); mm[k][s:s + m] += x[:m]
        c.progress(r, len(plan_["runs"]) * 3)
    hop = M.SR * 60; pad = M.SR; bs, bs2 = [], []; mixof = lambda a, z: sum(np.asarray(mm[k][a:z]) for k in names)
    for a in range(0, total, hop):
        x = mixof(a, min(total, a + hop)); bs.append(M.blocks(x)); bs2.append(M.blocks(M.downmix(x)))
    def measure(b):
        ms = np.concatenate(b); d = M.dialogue_blocks(ms, spans) if mode == "dialogue" and spans else ms; return M.loudness(d if len(d) > 4 else ms)
    l6, l2 = measure(bs), measure(bs2); g6, g2 = (10 ** (min(24, target - l) / 20) if l > -69 else 1.0 for l in (l6, l2)); paths = {}
    # A limiter lowers loudness slightly on dense mixes: measure once more and correct.
    for ch, g, name in ((6, g6, "surround"), (2, g2, "stereo")):
        for attempt in range(2):
            f = c.work / f"{name}.wav"; again = []
            with sf.SoundFile(f, "w", M.SR, ch, "PCM_24") as w:
                for a in range(0, total, hop):
                    p0 = max(0, a - pad); z = min(total, a + hop); x = mixof(p0, min(total, z + pad)); x = (x if ch == 6 else M.downmix(x)) * np.float32(g); x = M.limit(x, ceil)[a - p0: a - p0 + z - a]; w.write(x); again.append(M.blocks(x))
            got = measure(again); off = target - got if got > -69 else 0
            if abs(off) < .3:
                break
            g *= 10 ** (off / 20)
        paths[name] = f; paths[name + "_lufs"] = round(got, 2)
    if prof["stems"]:
        for k in names:
            f = c.work / f"stem-{k}.wav"
            with sf.SoundFile(f, "w", M.SR, 6, "PCM_24") as w:
                for a in range(0, total, hop):
                    w.write(np.clip(np.asarray(mm[k][a:a + hop]) * np.float32(g6), -1, 1))
            paths["stem_" + k] = f
    return paths


def do_master(c: Ctx):
    snap = c.snap; prof = snap["profile"]; out = next(x for x in prof["outputs"] if x["aspect"] == c.task["ref"]["aspect"]); w, h, fps = out["width"], out["height"], prof["fps"]; plan_ = PR.load_json(c.jobkey("plan.json")); clips = plan_["clips"]; enc = P.encoder(prof, fps); looks = P.grade_filter(snap["edit"].get("grade", "none"), snap["edit"].get("adjust")); looks2 = [x for x in looks]
    keys = {t["ref"]["shot"]: t["result"] for t in db().query("tasks", job=c.job["id"], stage="shots") if t["ref"]["aspect"] == out["aspect"]}; info = {k: db().get("cache", v) for k, v in keys.items()}; burn = snap["edit"].get("burn_in"); bc = PR.load_json(c.jobkey(f"subs/{burn}.json"), []) if burn else []

    def subs(a, b, name):
        cue = [(max(0, x - a), min(b - a, y - a), t) for x, y, t in bc if y > a and x < b]
        if not cue:
            return None
        f = c.work / f"{name}.ass"; f.write_text(MD.ass(cue, w, h), encoding="utf-8"); return f
    parts = []; black = []
    for t in plan_["titles"]:
        f = c.work / f"title-{t['kind']}.mp4"; e = snap["edit"]
        texts = ([("Title", "", e["opening_title"])] + ([("Credit", "{\\an5\\pos(%d,%d)}" % (w // 2, int(h * .62)), e["opening_by"])] if e.get("opening_by") else [])) if t["kind"] == "opening" else [("Title" if len(e["end_card"]) < 30 else "Credit", "", e["end_card"])]
        MD.card(texts, t["frames"] / fps, w, h, fps, enc, f, c.work); black.append((t["start"] / fps, (t["start"] + t["frames"]) / fps)); t["file"] = f
        if t["kind"] == "opening":
            parts.append(f)
    for i, cl in enumerate(clips):
        if c.cancelled():
            raise blender3d.Cancelled()
        inf = info[cl["shot"]]; src = c.fetch(inf["key"]); fit = "fill" if inf.get("crop") else prof["fit"]; nxt = clips[i + 1]["dissolve"] if i + 1 < len(clips) else 0; a = cl["in"] + cl["dissolve"]; b = cl["out"] - nxt; nf = inf["fps"]
        if cl["dissolve"]:
            pv = clips[i - 1]; pi = info[pv["shot"]]; d = c.work / f"x{i:05d}.mp4"; s0 = cl["start"] / fps; MD.dissolve(c.fetch(pi["key"]), (pv["out"] - cl["dissolve"]) * pi["fps"] / fps, src, cl["in"] * nf / fps, cl["dissolve"], w, h, fps, fit, pi["fps"], nf, looks, looks2, enc, d, subs(s0, s0 + cl["dissolve"] / fps, f"x{i}")); parts.append(d)
        s0 = (cl["start"] + cl["dissolve"]) / fps; f = c.work / f"c{i:05d}.mp4"
        MD.segment(src, a * nf / fps, b - a, w, h, fps, fit, nf, looks, enc, f, min(cl["fade_in"], (b - a) // 2), min(cl["fade_out"], (b - a) // 2), subs(s0, s0 + (b - a) / fps, f"c{i}"), c.cancelled); parts.append(f)
        if cl["fade_in"]:
            black.append((cl["start"] / fps - .1, (cl["start"] + cl["fade_in"]) / fps))
        if cl["fade_out"]:
            black.append(((cl["start"] + cl["out"] - cl["in"] - cl["fade_out"]) / fps, (cl["start"] + cl["out"] - cl["in"]) / fps + .1))
        src.unlink(missing_ok=True) if nxt == 0 and len(clips) > 40 else None; c.progress(i + 1, len(clips) * 2)
    parts += [t["file"] for t in plan_["titles"] if t["kind"] == "end"]; silent = c.work / "picture.mp4"; MD.concat(parts, silent); audio = build_audio(c, plan_)
    target, ceil, mode = M.TARGETS[prof["loudness"]]; tr = []
    for t in prof["tracks"]:
        src = "surround" if t["channels"] == 6 else "stereo"; dn = int(max(-31, min(-1, round(audio[src + "_lufs"])))); tr.append((audio[src], t["codec"], t["channels"], t["bitrate"], {"ac3": "Dolby Digital 5.1" if t["channels"] == 6 else "Dolby Digital Stereo", "aac": "Stereo"}[t["codec"]], dn))
    langs = snap["options"]["subtitles"]; st = [(c.fetch(c.jobkey(f"subs/{l}.srt")), S.LANGUAGES[l][2], S.LANGUAGES[l][0]) for l in langs]; st = [x for x in st if x[0].stat().st_size > 0]
    final = c.work / "master.mp4"; MD.mux(silent, tr, st, {"title": c.job["title"], "encoder": "StudioVoice", "comment": f"{P.QUALITY[prof['quality']][0]} · {C.LOOKS[snap['options']['look']]}"}, final); lead = "surround" if prof["tracks"][0]["channels"] == 6 else "stereo"; iw, ih = P.render_size(prof, out)
    rep = MD.qc(final, {"width": w, "height": h, "codec": prof["codec"], "fps": fps, "tracks": prof["tracks"], "subtitles": [x[1] for x in st], "seconds": plan_["frames"] / fps, "loudness": target, "loudness_mode": mode, "peak": ceil, "dialogue_lufs": audio[lead + "_lufs"] if mode == "dialogue" else None, "black_ok": black})
    native = all(i["fps"] >= fps - .01 for i in info.values()); rep["picture"] = {"rendered_at": f"{iw}×{ih}", "delivered_at": f"{w}×{h}", "upscaled": iw < w, "frame_rate": "native" if native else "motion-interpolated", "look": snap["options"]["look"]}; rep["sound"] = {"target": M.TARGET_LABELS[prof["loudness"]], "stereo_lufs": audio["stereo_lufs"], "surround_lufs": audio["surround_lufs"]}
    proxy = None
    if prof["codec"] != "h264" or prof["tracks"][0]["codec"] != "aac":   # browsers cannot play HEVC/AC-3 reliably
        pf = c.work / "proxy.mp4"; MD.run([*MD.FF, "-i", silent, "-i", audio["stereo"], "-map", "0:v:0", "-map", "1:a:0", "-vf", "scale='min(1280,iw)':-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", pf]); proxy = c.jobkey(f"proxy-{out['aspect'].replace(':', 'x').replace('.', '-')}.mp4"); blobs().put(proxy, pf)
    slug = "".join(ch if ch.isalnum() and ch.isascii() else "-" for ch in c.job["title"]).strip("-").lower()[:50] or "film"; tag = out["aspect"].replace(":", "x").replace(".", "-"); poster = c.work / "poster.jpg"; MD.run([*MD.FF, "-ss", str(plan_["frames"] / fps * .38), "-i", final, "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "3", poster]); pk = c.jobkey(f"poster-{tag}.jpg"); blobs().put(pk, poster)
    base = f"{c.job['id']}-{tag}"; own, pid = c.job["owner"], c.job["project"]; ids = []
    m = PR.add_media(own, pid, "video", final, f"{slug}-{tag}-{prof['resolution']}.mp4", "video/mp4", id="m" + digest(base)[:16], role="master", job=c.job["id"], aspect=out["aspect"], width=w, height=h, fps=fps, seconds=rep["seconds"], qc=rep, poster=pk, proxy=proxy, companion_of=prof["aspects"][0] if out["aspect"] != prof["aspects"][0] else None); ids.append(m["id"])
    if out["aspect"] == prof["aspects"][0]:
        extra = ([("surround", "5.1 WAV master, 24-bit 48 kHz", "5-1-master.wav")] if prof["audio"] == "wav_master" else []) + ([(f"stem_{k}", f"5.1 {k} stem", f"stem-{k}.wav") for k in ("dialogue", "music", "effects")] if prof["stems"] else [])
        for k, lab, nm in extra:
            ids.append(PR.add_media(own, pid, "audio", audio[k], f"{slug}-{nm}", "audio/wav", id="m" + digest(base, k)[:16], role="master_audio", label=lab, job=c.job["id"], seconds=rep["seconds"])["id"])
        for l in langs:
            ids.append(PR.add_media(own, pid, "subtitle", c.fetch(c.jobkey(f"subs/{l}.srt")), f"{slug}-{l}.srt", "application/x-subrip", id="m" + digest(base, l)[:16], role="subtitle", language=l, job=c.job["id"])["id"])

    def add(j):
        j["outputs"] = list(dict.fromkeys(j["outputs"] + ids)); return j
    db().update("jobs", c.job["id"], add)


def do_voice_track(c: Ctx):
    import soundfile as sf
    snap, o = c.snap, c.snap["options"]; gap = int(max(0, min(3000, int(o.get("pause_ms", 450)))) / 1000 * M.SR); parts, index, at = [], [], 0
    for _, h in timeline(snap["storyboard"], snap["edit"]):
        for d in h["dialogue"]:
            if d["speaker"] == "NARRATOR" and not o.get("narration", True):
                continue
            e = db().get("cache", speech_key(snap, d, snap["lexicon"], snap["sarvam"])[0]); x, _ = sf.read(c.fetch(e["key"]), dtype="float32"); index.append({"start": round(at / M.SR, 3), "speaker": d["speaker"], "text": d["text"]}); parts += [x, np.zeros(gap, np.float32)]; at += len(x) + gap
    if not parts:
        raise Refused("There is no dialogue to record.")
    x = np.concatenate(parts[:-1])[:, None]; g = 10 ** ((-16 - M.loudness(M.blocks(np.repeat(x, 2, 1)))) / 20); x = M.limit(x * np.float32(g), -1); f = c.work / "voices.wav"; sf.write(f, x, M.SR, subtype="PCM_24")
    m = PR.add_media(c.job["owner"], c.job["project"], "audio", f, "dialogue-track.wav", "audio/wav", id="m" + digest(c.job["id"])[:16], role="voice_track", job=c.job["id"], seconds=round(len(x) / M.SR, 2), index=index); patch("jobs", c.job["id"], outputs=[m["id"]])


def still_frames(c, spec, out_name, w, h):
    folder = c.work / "still"; f = spec.pop("frames", [1])[0]; spec["frames"] = [f]
    (artwork_frames if spec["look"] == "artwork" else blender3d.render)(spec, folder, c.fetch, c.progress, c.cancelled); return folder / f"f{f:06d}.png"


def do_preview(c: Ctx):
    snap = c.snap; scene, shot = c.shot(c.task["ref"]["shot"]); look = snap["options"]["look"]; k = "2d" if look == "2d" else "realistic"; spec = blender3d.build_spec(snap, scene, shot, k, 512, 288, "16:9", 24, 8 if k != "2d" else 6, shot["seconds"], {})
    for x in spec["cast"]:
        if shot["dialogue"] and x["name"] == shot["dialogue"][0]["speaker"] and shot["dialogue"][0].get("extension") != "V.O.":
            x["act"]["visemes"] = [[shot["seconds"] / 2 - .12, shot["seconds"] / 2 + .15, "EE", 1]]
    spec["frames"] = [max(1, int(shot["seconds"] * 12))]; key = digest("preview", blender3d.VERSION, spec); rec = f"projects/{c.job['project']}/previews/{key}.jpg"
    if not blobs().exists(rec):
        png = still_frames(c, spec, key, 512, 288); jpg = c.work / "p.jpg"; MD.run([*MD.FF, "-i", png, "-q:v", "3", jpg]); blobs().put(rec, jpg)

    def fn(d):
        d = d or {"id": c.job["project"], "project": c.job["project"], "frames": {}}; d["frames"][shot["id"]] = rec; return d
    db().update("previews", c.job["project"], fn)


def do_still(c: Ctx):
    snap = c.snap; o = snap["options"]; scene, shot = c.shot(o["shot"]); out = snap["profile"]["outputs"][0]; look = o["look"] if o["look"] != "ai" else "realistic"; k = "2d" if look == "2d" else "realistic"; spec = blender3d.build_spec(snap, scene, shot, k, out["width"], out["height"], out["aspect"], 24, {"draft": 16, "standard": 64, "final": 192}[snap["profile"]["quality"]] if k != "2d" else 16, shot["seconds"], {}); spec["frames"] = [max(1, min(int(shot["seconds"] * 24), int(float(o.get("at", .5)) * shot["seconds"] * 24)))]
    if look == "artwork":
        spec = with_figures(spec, snap, scene); folder = c.work / "still"; artwork_frames(spec, folder, c.fetch); png = folder / f"f{spec['frames'][0]:06d}.png"
    else:
        png = still_frames(c, spec, "still", out["width"], out["height"])
    fmt = o.get("format", "png"); f = c.work / f"still.{fmt}"; looks = P.grade_filter(snap["edit"].get("grade", "none"), snap["edit"].get("adjust")); MD.run([*MD.FF, "-i", png, *(["-vf", ",".join(looks) + ",format=rgb24"] if looks else []), *(["-q:v", "2"] if fmt == "jpg" else []), f]); v = MD.probe(f)["streams"][0]
    if (v["width"], v["height"]) != (out["width"], out["height"]):
        raise MD.MediaError("The still did not match the requested size.")
    m = PR.add_media(c.job["owner"], c.job["project"], "image", f, f"scene{scene['index']:02d}-shot{shot['index']:02d}-{out['aspect'].replace(':', 'x')}.{fmt}", "image/png" if fmt == "png" else "image/jpeg", id="m" + digest(c.job["id"])[:16], role="still", job=c.job["id"], width=out["width"], height=out["height"], aspect=out["aspect"]); patch("jobs", c.job["id"], outputs=[m["id"]])


def do_portrait(c: Ctx):
    """Casting portraits: same person, different faces, so the owner can pick a canonical look."""
    snap, o = c.snap, c.snap["options"]; n = c.task["ref"]["variant"]; ch = json.loads(json.dumps(next(x for x in snap["characters"] if x["id"] == o["character"])))
    if o.get("vary"):
        ch["face_seed"] = f"{ch['id']}-{o.get('round', 0)}-{n}"
    ch["name"] = "X"; snap2 = {**snap, "characters": [ch]}; shot = {"id": "0" * 12, "size": "medium_close", "move": "static", "height": "eye", "subject": "X", "over": None, "cast": ["X"], "side": "left", "dialogue": [], "acts": {"X": {"clip": "idle", "emotion": "happy" if o.get("smile", True) else "neutral", "intensity": .35}}}
    spec = blender3d.build_spec(snap2, {"location": "studio", "place": "studio", "time": "DAY"}, shot, "2d" if o.get("look") == "2d" else "realistic", 640, 640, "1:1", 24, 40, 2, {}); spec["frames"] = [30]; png = still_frames(c, spec, "p", 640, 640); m = PR.add_media(c.job["owner"], c.job["project"], "image", png, f"portrait-{n + 1}.png", "image/png", id="m" + digest(c.job["id"], n)[:16], role="portrait", character=ch["id"], face_seed=ch.get("face_seed"), job=c.job["id"])
    def add(j):
        j["outputs"] = sorted(set(j["outputs"] + [m["id"]])); return j
    db().update("jobs", c.job["id"], add)


HANDLERS = {"speech": do_speech, "shots": do_shots, "sound": do_sound, "subtitles": do_subtitles, "master": do_master, "voice_track": do_voice_track, "preview": do_preview, "still": do_still, "portrait": do_portrait}
