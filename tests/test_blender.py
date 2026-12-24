"""Real Blender renders at postage-stamp size. Skipped where bpy is not installed."""
import importlib.util
import json
import subprocess
import sys

import cv2
import numpy as np
import pytest

from studiovoice.engines import blender3d

from studiovoice.blender import body as B
from tests.conftest import ROOT

pytestmark = pytest.mark.skipif(importlib.util.find_spec("bpy") is None, reason="bpy not installed")
A = {"id": "a", "name": "A", "gender": "male", "age": 34, "outfit": "shirt", "hair": "side", "facial_hair": "moustache", "top_rgb": [.05, .1, .4]}


def shoot(tmp, name, **k):
    s = {"look": "realistic", "location": "street", "time": "DAY", "weather": "", "cast": [{**A, "act": {"clip": "idle"}}], "shot": {"size": "full", "subject": "A", "cast": ["A"], "move": "static"}, "seconds": 1, "fps": 24, "width": 320, "height": 180, "aspect": 16 / 9, "samples": 4, "frames": [6], "out": str(tmp / name), **k}; f = tmp / f"{name}.json"; f.write_text(json.dumps(s)); r = subprocess.run([sys.executable, "-m", "studiovoice.blender.render_shot", str(f)], cwd=ROOT, capture_output=True, text=True); assert r.returncode == 0, r.stderr[-1500:]
    return cv2.imread(str(tmp / name / f"f{s['frames'][0]:06d}.png")).astype(float)


def test_wider_and_taller_formats_show_real_extra_picture(tmp_path):
    """The centre of every format matches 16:9; the extra area is new scenery, not padding or stretch."""
    base = shoot(tmp_path, "w"); wide = shoot(tmp_path, "s", width=430, height=180, aspect=2.39); tall = shoot(tmp_path, "t", width=320, height=224, aspect=320 / 224); assert np.abs(wide[:, 55:375] - base).mean() < 9 and np.abs(tall[22:202] - base).mean() < 9
    for extra in (wide[:, :50], wide[:, 380:], tall[:20], tall[204:]):
        assert extra.std() > 2


@pytest.mark.parametrize("look", ["realistic", "2d"])
def test_mouth_moves_with_the_sound(tmp_path, look):
    k = dict(look=look, location="studio", shot={"size": "close_up", "subject": "A", "cast": ["A"], "move": "static", "dof": False}, width=240, height=136); v = [[.1, .5, "AA", 1.1]]; a = shoot(tmp_path, "c" + look, cast=[{**A, "act": {"clip": "idle", "visemes": []}}], **k); b = shoot(tmp_path, "o" + look, cast=[{**A, "act": {"clip": "idle", "visemes": v}}], **k); assert np.abs(a - b).max() > 60


def test_every_set_and_outfit_builds(tmp_path):
    from studiovoice.screenplay import catalog as C
    outfits = list(C.OUTFITS); hair = list(C.HAIR)
    code = "import sys,json;sys.path.insert(0,'.');from studiovoice.blender import render_shot as R\nfor s in json.load(open(sys.argv[1])): R.build(s); print('built',s['location'])"; specs = []
    for i, loc in enumerate(C.LOCATIONS):
        g = "female" if outfits[i % len(outfits)] in ("saree", "salwar") else "male"; specs.append({"look": "2d" if i % 4 == 0 else "realistic", "location": loc, "time": list(C.TIMES)[i % 4], "weather": list(C.WEATHER)[i % 5], "cast": [{**A, "gender": g, "outfit": outfits[i % len(outfits)], "hair": hair[i % len(hair)], "facial_hair": "none" if g == "female" else list(C.FACIAL)[i % 4], "act": {"clip": list(C.CLIPS)[i % len(C.CLIPS)]}}], "shot": {"size": list(C.SIZES)[i % len(C.SIZES)], "subject": "A", "cast": ["A"], "move": list(C.MOVES)[i % len(C.MOVES)]}, "seconds": 1, "fps": 24, "width": 64, "height": 36, "aspect": 16 / 9, "samples": 1, "out": str(tmp_path)})
    f = tmp_path / "s.json"; f.write_text(json.dumps(specs)); r = subprocess.run([sys.executable, "-c", code, str(f)], cwd=ROOT, capture_output=True, text=True); assert r.returncode == 0 and r.stdout.count("built") == len(C.LOCATIONS), r.stderr[-1500:]


def test_face_is_stable_and_individual():
    a, b, c = B.Body({**A}), B.Body({**A}), B.Body({**A, "id": "other"}); assert np.array_equal(a.v, b.v) and np.abs(a.v - c.v).max() > .002


def test_feet_stay_on_the_floor():
    b = B.Body(A)
    for clip in ("idle", "walk", "talk_a", "argue_a"):
        m = B.retarget(b, clip, 4, 24); low = np.minimum(m["bones"][:, m["order"]["LeftToeBase"], 2], m["bones"][:, m["order"]["RightToeBase"], 2]); rest = b.bone("LeftToeBase")[0][2]; assert np.abs(low - rest).max() < .09, clip


def test_every_clip_fits_any_length():
    for clip in B.clip_index()["clips"]:
        q, r = B.sample_clip(clip, 31.5, 24, 5); assert len(q) == len(r) == 757 and not np.isnan(q).any()


def test_actors_on_a_transparent_layer(tmp_path):
    """2.5D films the built-in cast over the owner's artwork, so the layer must be clear around them."""
    import cv2
    s = {"look": "realistic", "location": "street", "time": "DAY", "cutout": True, "cast": [{"id": "n", "name": "N", "gender": "female", "age": 26, "outfit": "saree", "act": {"clip": "idle"}}], "shot": {"size": "full", "subject": "N", "cast": ["N"]}, "seconds": .2, "fps": 24, "width": 256, "height": 144, "aspect": 16 / 9, "samples": 2, "frames": [2]}
    blender3d.render(s, tmp_path, lambda k: k); a = cv2.imread(str(tmp_path / "f000002.png"), cv2.IMREAD_UNCHANGED); assert a.shape[2] == 4 and a[5, 5, 3] == 0 and .02 < (a[..., 3] > 200).mean() < .5
