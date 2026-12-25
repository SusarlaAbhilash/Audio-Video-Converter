"""Clips made elsewhere take the place of shots: real files, real encodes, only neural speech and Blender replaced."""
import json
import subprocess

import numpy as np
import pytest

from studiovoice import pipeline as PL
from studiovoice.engines import imported
from studiovoice.master import profile as P
from studiovoice.store.blobs import blobs
from tests.test_api import film
from tests.test_pipeline import TR, go


@pytest.fixture(autouse=True)
def tiny(monkeypatch):
    monkeypatch.setitem(P.RESOLUTIONS, "720p", ("tiny", None, 144))


def clip(path, seconds=8.0, say=(3.0, 5.0), sound=True, size="640x360", rate=24, colour="red"):
    """A plain red picture with a moving mark; soft sea noise with one stretch of loud 'speech'."""
    a = ["-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=.01:r=48000:d={seconds}", "-f", "lavfi", "-i", f"sine=f=700:r=48000:d={seconds}"] if sound else []
    f = "[0:v]null[v]"
    if sound:
        f += f";[2:a]volume='if(between(t,{say[0]},{say[1]}),.5+.4*sin(2*PI*4*t),0)':eval=frame[s];[1:a][s]amix=2:normalize=0,aformat=channel_layouts=stereo[a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={rate}:d={seconds},colorchannelmixer=rr=1:gg=.1:bb=.1" if colour == "red" else f"testsrc2=s={size}:r={rate}:d={seconds}", *a, "-filter_complex", f, "-map", "[v]", *(["-map", "[a]", "-c:a", "aac"] if sound else []), "-pix_fmt", "yuv420p", str(path)], check=True); return path


def put(client, p, path, kind="video", name=None):
    r = client.post(f"/api/projects/{p['id']}/media", data={"kind": kind}, files={"file": (name or path.name, path.read_bytes(), "video/mp4")}); assert r.status_code == 201, r.text; return r.json()


def use(client, p, sid, want):
    return client.patch(f"/api/projects/{p['id']}/shots/{sid}", json={"changes": {"clip": want}})


def shots(p):
    return [h for s in p["storyboard"]["scenes"] for h in s["shots"]]


def talking(p, who="NILA"):
    return next(h for h in shots(p) if h["dialogue"] and h["dialogue"][0]["speaker"] == who)


def made(client, p, j):
    d = client.get(f"/api/jobs/{j}?details=true").json(); assert d["status"] == "done", d["error"]; m = [x for x in client.get(f"/api/projects/{p['id']}/media").json() if x["meta"].get("job") == j]; v = [x for x in m if x["kind"] == "video"]; assert v and all(x["meta"]["qc"]["passed"] for x in v), [c for x in v for c in x["meta"]["qc"]["checks"] if not c["ok"]]
    return d, m, v, PL.PR.load_json(f"projects/{p['id']}/jobs/{j}/plan.json")


def test_attach_adjust_and_remove(client, fakes, tmp_path):
    p = film(client); h = talking(p); m = put(client, p, clip(tmp_path / "Meena speaks.mp4")); url = f"/api/projects/{p['id']}"
    r = use(client, p, h["id"], {"media": m["id"]}); assert r.status_code == 200, r.text; c = r.json()["clip"]
    assert c["sound"] == "clip" and (c["width"], c["height"]) == (640, 360) and abs(c["seconds"] - 8) < .1 and abs(r.json()["seconds"] - 8) < .1; assert abs(c["say"][0] - 3) < .3 and abs(c["say"][1] - 5) < .3, c["say"]     # it heard where the talking is
    u = client.get(f"{url}/previews").json(); assert client.get(u[h["id"]]).content[:2] == b"\xff\xd8"                               # the storyboard shows the clip at once
    assert client.delete(f"/api/media/{m['id']}").status_code == 409
    assert use(client, p, h["id"], {"media": m["id"], "say": [5, 5]}).status_code == 422 and use(client, p, h["id"], {"media": m["id"], "gain": 90}).status_code == 422 and use(client, p, h["id"], {"media": m["id"], "key": "../../etc/passwd"}).status_code == 422
    r = use(client, p, h["id"], {"media": m["id"], "sound": "voices", "fit": "fit", "gain": 3}); c = r.json()["clip"]; assert (c["sound"], c["fit"], c["gain"]) == ("voices", "fit", 3) and client.get(f"{url}/previews").json()[h["id"]] != u[h["id"]]
    assert client.patch(f"{url}/shots/{h['id']}", json={"changes": {"seconds": 30}}).json()["seconds"] == pytest.approx(12, abs=.1)      # never longer than the clip can be slowed
    assert use(client, p, h["id"], {"media": m["id"], "sound": "clip"}).json()["seconds"] == pytest.approx(8, abs=.1)
    r = client.post(f"{url}/storyboard", json={}).json(); assert talking(r)["clip"]["media"] == m["id"] and not r["storyboard"]["lost_clips"]
    r = use(client, p, h["id"], None).json(); assert r["clip"] is None and r["seconds"] == h["seconds"] and h["id"] not in client.get(f"{url}/previews").json(); assert client.delete(f"/api/media/{m['id']}").status_code == 204


def test_wrong_files_are_refused(client, fakes, tmp_path):
    p, other = film(client), film(client); h = talking(p); foreign = put(client, other, clip(tmp_path / "a.mp4", 2)); assert use(client, p, h["id"], {"media": foreign["id"]}).status_code == 422 and use(client, p, h["id"], {"media": "nope"}).status_code == 422 and use(client, p, "nope", {"media": foreign["id"]}).status_code == 404
    long = put(client, p, clip(tmp_path / "long.mp4", 64, size="64x36", rate=5)); r = use(client, p, h["id"], {"media": long["id"]}); assert r.status_code == 422 and "60 seconds" in r.text
    mute = put(client, p, clip(tmp_path / "mute.mp4", 4, sound=False)); r = use(client, p, h["id"], {"media": mute["id"]}); assert r.json()["clip"]["sound"] == "voices"; assert use(client, p, h["id"], {"media": mute["id"], "sound": "clip"}).status_code == 422


def test_rewriting_the_line_reports_the_lost_clip(client, fakes, tmp_path):
    p = film(client); h = talking(p); m = put(client, p, clip(tmp_path / "x.mp4", 4)); use(client, p, h["id"], {"media": m["id"]}); d = client.get(f"/api/projects/{p['id']}").json()
    client.put(f"/api/projects/{p['id']}", json={"script": d["script"].replace("You never told me!", "Why did you hide it from me?"), "script_rev": d["script_rev"]}); r = client.post(f"/api/projects/{p['id']}/storyboard", json={}).json(); assert r["storyboard"]["lost_clips"] == ["x.mp4"]


def stem(m, name):
    f = blobs().path(next(x for x in m if x["kind"] == "audio" and name in x["name"])["key"]); return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32).reshape(-1, 6)


def test_a_film_with_a_talking_clip(client, fakes, drain, tmp_path):
    """The clip is seen and heard, its line is not recorded twice, captions sit on the speech, nothing is rendered for it."""
    p = film(client); client.put(f"/api/projects/{p['id']}", json={"translations": TR, "edit": {"opening_title": "", "grade": "none"}, "sound": {**p["sound"], "ambience": False, "foley": False, "music": False}}); h = talking(p)
    m = put(client, p, clip(tmp_path / "talk.mp4", rate=30)); assert use(client, p, h["id"], {"media": m["id"]}).status_code == 200
    client.put(f"/api/projects/{p['id']}", json={"edit": {"opening_title": "", "grade": "none", "trims": {h["id"]: [1.0, .5]}}}); e = client.post(f"/api/projects/{p['id']}/estimate", json={}).json(); assert e["imported"] == 1
    j = go(client, p, stems=True, aspects=["2.39"]); drain(); d, files, v, plan = made(client, p, j); n = len(shots(p)); assert fakes["speech"] == 2 and fakes["render"] == 2 * (n - 1) and len(v) == 2
    c = next(x for x in plan["clips"] if x["shot"] == h["id"]); fps = plan["fps"]; at = c["start"] / fps; assert c["out"] - c["in"] == pytest.approx(6.5 * fps, abs=2)
    x = stem(files, "dialogue"); rms = lambda a, b: float(np.sqrt((x[int((at + a) * 48000):int((at + b) * 48000)] ** 2).mean())); assert rms(2.2, 3.8) > 8 * rms(.2, 1.7) and rms(2.2, 3.8) > 8 * rms(4.5, 6)       # 3–5 s in the clip, one second trimmed off
    cue = [q for q in PL.PR.load_json(f"projects/{p['id']}/jobs/{j}/subs/te.json") if "చెప్పలేదు" in q[2]]; assert cue and abs(cue[0][0] - (at + 2)) < .35 and cue[-1][1] < at + 5
    main = next(x for x in v if x["meta"]["aspect"] == "2.39"); assert main["meta"]["qc"]["picture"]["imported_shots"] == 1 and main["meta"]["qc"]["picture"]["imported_size"] == "640×360" and not main["meta"]["qc"]["picture"]["imported_enlarged"]
    px = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at + 3), "-i", str(blobs().path(main["key"])), "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout, np.uint8).reshape(-1, 3).mean(0); assert px[0] > 2.5 * px[1] and px[0] > 2.5 * px[2]
    k = fakes["render"]; client.patch(f"/api/projects/{p['id']}/shots/{h['id']}", json={"changes": {"clip": {"media": m["id"], "gain": -12}}}); j2 = go(client, p, stems=True, aspects=["2.39"]); drain(); _, f2, _, _ = made(client, p, j2); assert fakes["render"] == k
    old = x; x = stem(f2, "dialogue"); other = next(q for q in plan["clips"] if q["shot"] != h["id"] and q["lines"]); a = other["start"] / fps; r = lambda s, t0, t1: float(np.sqrt((s[int(t0 * 48000):int(t1 * 48000)] ** 2).mean())); assert r(x, at + 2.2, at + 3.8) / r(x, a + .3, a + 1) < .5 * r(old, at + 2.2, at + 3.8) / r(old, a + .3, a + 1)       # the volume control is heard


def test_silent_clip_under_our_voices(client, fakes, drain, tmp_path):
    p = film(client); client.put(f"/api/projects/{p['id']}", json={"translations": TR, "edit": {"opening_title": ""}}); h = talking(p); need = .22 + max(.5, len(h["dialogue"][0]["text"].split()) / 2.6) + .38
    m = put(client, p, clip(tmp_path / "short.mp4", round(need / 1.3, 2), sound=False)); use(client, p, h["id"], {"media": m["id"]}); j = go(client, p); drain(); made(client, p, j); assert fakes["speech"] == 3       # slowed a little to cover the line
    m = put(client, p, clip(tmp_path / "tiny.mp4", .6, sound=False)); use(client, p, h["id"], {"media": m["id"]}); j = go(client, p); drain(); d = client.get(f"/api/jobs/{j}").json(); assert d["status"] == "failed" and "tiny.mp4" in d["error"] and "longer clip" in d["error"]


def test_trimming_a_clip_does_not_cut_or_move_the_narration(client, fakes, drain, tmp_path):
    p = film(client, "EXT. BEACH - EVENING\n\nNARRATOR (V.O.)\nThe sea was silent that evening.\n\nMEENA\nThe boats are late tonight.\n"); h = next(h for h in shots(p) if any(d["speaker"] == "NARRATOR" for d in h["dialogue"])); m = put(client, p, clip(tmp_path / "n.mp4", 10)); assert use(client, p, h["id"], {"media": m["id"]}).status_code == 200
    client.put(f"/api/projects/{p['id']}", json={"translations": {"te": {"The sea was silent that evening.": "సముద్రం", "The boats are late tonight.": "పడవలు"}}, "edit": {"opening_title": "", "trims": {h["id"]: [1.3, 0]}}}); j = go(client, p); drain(); _, _, _, plan = made(client, p, j); c = next(x for x in plan["clips"] if x["shot"] == h["id"]); own = [d["id"] for d in h["dialogue"] if d["speaker"] == "NARRATOR"]; assert c["lines"][own[0]]["at"] - c["in"] / plan["fps"] == pytest.approx(.22, abs=.05)


def test_a_film_made_only_of_clips_needs_no_paid_key(client, fakes, drain, tmp_path):
    p = film(client); client.put(f"/api/projects/{p['id']}", json={"translations": TR, "edit": {"opening_title": ""}}); m = put(client, p, clip(tmp_path / "c.mov", 4)); hs = shots(p); body = {"kind": "movie", "options": {"look": "ai", "quality": "draft", "aspects": ["16:9"]}}
    for h in hs[:-1]:
        use(client, p, h["id"], {"media": m["id"]})
    assert "provider key" in client.post(f"/api/projects/{p['id']}/jobs", json=body).text                                  # one shot still needs the paid model
    use(client, p, hs[-1]["id"], {"media": m["id"]}); r = client.post(f"/api/projects/{p['id']}/jobs", json=body); assert r.status_code == 202, r.text; assert r.json()["estimate"]["usd"] == 0; drain(); made(client, p, r.json()["id"]); assert fakes["render"] == 0 and client.get("/api/status").json()["ai_spent_usd"] == 0
    s = client.post(f"/api/projects/{p['id']}/jobs", json={"kind": "still", "options": {"look": "ai", "shot": hs[0]["id"], "resolution": "1080p", "aspects": ["1.43"], "format": "jpg"}}); assert s.status_code == 202, s.text; client.post(f"/api/projects/{p['id']}/jobs", json={"kind": "previews", "options": {"look": "ai"}}); drain()
    f = next(x for x in client.get(f"/api/projects/{p['id']}/media").json() if x["meta"].get("role") == "still"); assert (f["meta"]["width"], f["meta"]["height"]) == (1544, 1080) and fakes["render"] == 0 and len(client.get(f"/api/projects/{p['id']}/previews").json()) == len(hs)


def test_vertical_phone_video_and_odd_frame_rates(tmp_path):
    a = clip(tmp_path / "p.mp4", 2, size="320x640", rate=15); b = tmp_path / "turned.mp4"; subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(a), "-c", "copy", str(b)], check=True)
    c = imported.describe(b, {"id": "m", "key": "k", "name": "turned.mp4"}); assert (c["width"], c["height"]) == (640, 320)
    for fit in ("fill", "fit"):
        o = tmp_path / f"{fit}.mp4"; assert imported.film(b, {**c, "fit": fit}, 344, 144, 24, 40, o) == 1; s = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(o)], capture_output=True, check=True).stdout)["streams"]; assert len(s) == 1 and (s[0]["width"], s[0]["height"], s[0]["nb_read_frames"]) == (344, 144, "40")
