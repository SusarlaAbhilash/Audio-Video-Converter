"""Project documents. Large parts (script, storyboard) live in blob storage; the document stays small."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .store.blobs import blobs
from .store.db import db, new_id, now, patch

DEFAULT_EDIT = {"order": None, "trims": {}, "grade": "cinematic", "adjust": {}, "opening_title": "", "opening_by": "", "end_card": "", "burn_in": None, "dissolve_seconds": .8}
DEFAULT_SOUND = {"music": True, "music_gain": 0, "ambience": True, "ambience_gain": 0, "foley": True, "foley_gain": 0, "dialogue_gain": 0, "cues": [], "scene_music": {}, "narrate_actions": False, "pause_ms": 350}
DEFAULT_MASTER = {"resolution": "720p", "fps": 24, "aspects": ["16:9"], "companion": True, "fit": "fit", "codec": "h264", "audio": "stereo_aac", "loudness": "streaming", "quality": "standard", "stems": False, "subtitles": ["en", "te"], "look": "realistic"}


def save_json(key: str, obj):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    try:
        blobs().put(key, f.name)
    finally:
        Path(f.name).unlink(missing_ok=True)


def load_json(key: str, default=None):
    if not blobs().exists(key):
        return default
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "x.json"; blobs().get(key, p); return json.loads(p.read_text(encoding="utf-8"))


def create(owner: str, name: str) -> dict:
    pid = new_id("p"); doc = {"id": pid, "owner": owner, "name": name.strip()[:120] or "Untitled film", "created": now(), "updated": now(), "characters": [], "edit": dict(DEFAULT_EDIT), "sound": json.loads(json.dumps(DEFAULT_SOUND)), "master": json.loads(json.dumps(DEFAULT_MASTER)), "script_rev": 0, "storyboard_rev": 0, "stats": {}, "pace": "normal"}
    db().put("projects", pid, doc); return doc


def get(owner: str, pid: str) -> dict | None:
    d = db().get("projects", pid)
    return d if d and d["owner"] == owner and not d.get("deleting") else None


def full(p: dict) -> dict:
    return {**p, "script": load_json(f"projects/{p['id']}/script.json", ""), "storyboard": load_json(f"projects/{p['id']}/storyboard.json"), "translations": load_json(f"projects/{p['id']}/translations.json", {})}


def save_part(p: dict, part: str, value, **fields) -> dict:
    save_json(f"projects/{p['id']}/{part}.json", value)
    return patch("projects", p["id"], **fields)


def delete(p: dict):
    patch("projects", p["id"], deleting=True)
    for col in ("media", "jobs", "tasks"):
        for d in db().query(col, project=p["id"]):
            db().delete(col, d["id"])
    blobs().delete_prefix(f"projects/{p['id']}/"); db().delete("projects", p["id"])


def add_media(owner: str, project: str, kind: str, src: Path, name: str, content_type: str, **meta) -> dict:
    mid = meta.pop("id", None) or new_id("m"); ext = Path(name).suffix.lower(); key = f"projects/{project}/media/{mid}{ext}"
    blobs().put(key, src)
    d = {"id": mid, "owner": owner, "project": project, "kind": kind, "name": name[:200], "content_type": content_type, "size": Path(src).stat().st_size, "key": key, "created": now(), "meta": meta}
    db().put("media", mid, d); return d
