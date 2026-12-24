import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PASSWORD = "correct horse battery"


@pytest.fixture(scope="session")
def pwhash():
    from studiovoice.api.auth import hash_password
    return hash_password(PASSWORD, 2 ** 14)


@pytest.fixture
def env(tmp_path, pwhash):
    from studiovoice import config
    return config.reset(data_dir=tmp_path, database="sqlite", storage="local", owner_email="owner@example.com", password_hash=pwhash, session_secret="s" * 48, cookie_secure=False, model_dir=ROOT / "models", lease_seconds=30, daily_render_minutes=10 ** 6, max_attempts=3)


@pytest.fixture
def anon(env):
    from fastapi.testclient import TestClient
    from studiovoice.api.app import app
    return TestClient(app)


@pytest.fixture
def client(anon):
    assert anon.post("/api/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).status_code == 200
    anon.headers["X-CSRF-Token"] = anon.cookies["sv_csrf"]
    return anon


@pytest.fixture
def fakes(monkeypatch):
    """Replace only the two slow parts (neural speech, Blender); everything else runs for real."""
    import cv2
    from studiovoice.engines import blender3d
    from studiovoice.speech import align
    from studiovoice.speech import voices as V
    calls = {"speech": 0, "render": 0, "fail": {}}

    def speak(text, voice_id, lang, emotion="neutral", speed=1.0, key="", client=None):
        calls["speech"] += 1; n = int(24000 * max(.5, len(text.split()) / 2.6)); t = np.arange(n) / 24000
        return (np.sin(2 * np.pi * 170 * t) * (.5 + .5 * np.sin(2 * np.pi * 4 * t)) * .25).astype(np.float32), 24000

    def render(spec, folder, resolve, on_frame=lambda a, b: None, cancelled=lambda: False):
        calls["render"] += 1; who = spec["shot"]["seed"]; left = calls["fail"].get("*", 0)
        if left:
            calls["fail"]["*"] = left - 1; raise blender3d.RenderError("Blender stopped: injected")
        folder.mkdir(parents=True, exist_ok=True); total = spec.get("frames") or range(1, max(1, round(spec["seconds"] * spec["fps"])) + 1); im = np.zeros((spec["height"], spec["width"], 3), np.uint8); im[:] = [(who * 7) % 200 + 40, (who * 13) % 200 + 40, (who * 29) % 200 + 40]
        for f in total:
            k = im.copy(); x = int((f * 3) % max(4, spec["width"] - 6)); k[4:12, x:x + 6] = 255; k = np.dstack([k, np.where(k.max(2) == 255, 255, 0).astype(np.uint8)]) if spec.get("cutout") else k; cv2.imwrite(str(folder / f"f{f:06d}.png"), k, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        return len(total)
    monkeypatch.setattr(V, "speak", speak); monkeypatch.setattr(blender3d, "render", render); monkeypatch.setattr(align, "visemes", lambda *a: [[.1, .3, "AA", 1.0]]); monkeypatch.setattr(V.Kokoro, "directory", staticmethod(lambda: Path("/")))
    return calls


@pytest.fixture
def drain():
    import threading
    from studiovoice import worker
    from studiovoice.store.db import db, patch

    def run(limit=100000, name="w"):
        n = 0; stop = threading.Event()
        while n < limit:
            for t in db().query("tasks", status="queued"):       # skip the back-off wait
                if t.get("not_before"):
                    patch("tasks", t["id"], not_before=0)
            if not worker.run_one(name, stop, ("cpu", "render", "ai")):
                break
            n += 1
        return n
    return run


SCRIPT = """INT. LIVING ROOM - EVENING

NILA (26), a woman in a red saree, faces ARJUN (34), a man in a blue shirt.

NILA
(angry)
You never told me!

ARJUN
(sad)
నాన్న చివరి మాట నీ పేరే.

EXT. CITY STREET - NIGHT

Rain falls. ARJUN walks alone.

ARJUN (V.O.)
Some letters take twenty years.

FADE OUT.
"""
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
