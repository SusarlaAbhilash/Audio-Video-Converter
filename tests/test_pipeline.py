"""The real pipeline with only neural speech and Blender replaced. Real audio, encodes and QC."""
import threading

import pytest

from studiovoice import pipeline as PL
from studiovoice.engines import blender3d
from studiovoice.master import profile as P
from studiovoice.store.db import db, now, patch
from tests.test_api import film

TR = {"te": {"You never told me!": "చెప్పలేదు!", "Some letters take twenty years.": "ఇరవై ఏళ్ళు."}, "en": {"నాన్న చివరి మాట నీ పేరే.": "Your name."}}


@pytest.fixture(autouse=True)
def tiny(monkeypatch):
    monkeypatch.setitem(P.RESOLUTIONS, "720p", ("tiny", None, 144))


def ready(client, **f):
    p = film(client); client.put(f"/api/projects/{p['id']}", json={"translations": TR, **f}); return p


def go(client, p, **o):
    r = client.post(f"/api/projects/{p['id']}/jobs", json={"kind": "movie", "options": {"quality": "standard", **o}}); assert r.status_code == 202, r.text; return r.json()["id"]


def test_full_film(client, fakes, drain):
    p = ready(client, edit={"opening_title": "చివరి ఉత్తరం", "burn_in": "te"}); j = go(client, p, aspects=["2.39"], audio="dual_ac3", codec="hevc", stems=True, loudness="broadcast_us"); drain(); d = client.get(f"/api/jobs/{j}?details=true").json(); assert d["status"] == "done", d["error"]
    m = client.get(f"/api/projects/{p['id']}/media").json(); v = [x for x in m if x["kind"] == "video"]; assert {x["meta"]["aspect"] for x in v} == {"2.39", "16:9"} and all(x["meta"]["qc"]["passed"] for x in v), [c for x in v for c in x["meta"]["qc"]["checks"] if not c["ok"]]
    c = next(x for x in v if x["meta"]["aspect"] == "16:9"); assert c["meta"]["companion_of"] == "2.39"; assert sum(x["kind"] == "audio" for x in m) == 3 and {x["meta"]["language"] for x in m if x["kind"] == "subtitle"} == {"en", "te"}; assert client.get(v[0]["url"] + "?play=true").headers["content-type"] == "video/mp4" and client.get(f"/api/media/{v[0]['id']}/vtt/te").text.startswith("WEBVTT")
    n = fakes["render"]; j2 = go(client, p, aspects=["2.39"], codec="h264"); drain(); assert client.get(f"/api/jobs/{j2}").json()["status"] == "done" and fakes["render"] == n and fakes["speech"] == 3       # a new export re-renders nothing


def test_transient_failure_retries_only_that_shot(client, fakes, drain):
    p = ready(client); fakes["fail"]["*"] = 1; j = go(client, p); drain(); d = client.get(f"/api/jobs/{j}?details=true").json(); shots = [t for t in d["tasks"] if t["stage"] == "shots"]; assert d["status"] == "done" and sorted(t["attempt"] for t in shots)[-1] == 2 and fakes["render"] == len(shots) + 1


def test_permanent_failure_then_continue(client, fakes, drain):
    p = ready(client); fakes["fail"]["*"] = 3; j = go(client, p); drain(); d = client.get(f"/api/jobs/{j}").json(); assert d["status"] == "failed" and "injected" in d["error"]; before = fakes["speech"]; assert client.post(f"/api/jobs/{j}/retry").status_code == 200; drain(); assert client.get(f"/api/jobs/{j}").json()["status"] == "done" and fakes["speech"] == before


def test_worker_killed_mid_shot(client, fakes, drain):
    p = ready(client); j = go(client, p); stop = threading.Event()
    while not (t := next(iter(db().query("tasks", job=j, stage="shots", status="queued")), None)):
        drain(1)
    dead = PL.claim("dead", ("render",)); assert dead["stage"] == "shots" and PL.claim("other", ("render",))["id"] != dead["id"]
    for x in db().query("tasks", job=j, status="running"):
        patch("tasks", x["id"], lease=now() - 1)                         # both workers vanished
    drain(name="fresh"); assert client.get(f"/api/jobs/{j}").json()["status"] == "done"; c0 = db().get("jobs", j)["done"]; PL.finish(dead, "dead", 1); assert db().get("jobs", j)["done"] == c0        # late result is ignored
    assert t and not stop.is_set()


def test_cancel_stops_and_can_continue(client, fakes, drain):
    p = ready(client); j = go(client, p); drain(4); assert client.post(f"/api/jobs/{j}/cancel").json()["status"] == "cancelled" and drain() == 0; client.post(f"/api/jobs/{j}/retry"); drain(); assert client.get(f"/api/jobs/{j}").json()["status"] == "done"


def test_edit_reorder_trim_dissolve(client, fakes, drain):
    p = ready(client); ids = [h["id"] for s in p["storyboard"]["scenes"] for h in s["shots"]]; client.patch(f"/api/projects/{p['id']}/shots/{ids[2]}", json={"changes": {"transition": "dissolve"}}); client.put(f"/api/projects/{p['id']}", json={"edit": {"order": ids[::-1], "trims": {ids[0]: [.5, .5]}, "opening_title": ""}}); client.patch(f"/api/projects/{p['id']}/shots/{ids[1]}", json={"changes": {"disabled": True}}); j = go(client, p); drain(); assert client.get(f"/api/jobs/{j}").json()["status"] == "done"
    pl = PL.PR.load_json(f"projects/{p['id']}/jobs/{j}/plan.json"); assert [c["shot"] for c in pl["clips"]] == [i for i in ids[::-1] if i != ids[1]] and next(c for c in pl["clips"] if c["shot"] == ids[0])["in"] == 12 and any(c["dissolve"] for c in pl["clips"])
    v = [m for m in client.get(f"/api/projects/{p['id']}/media").json() if m["kind"] == "video"][0]; assert v["meta"]["qc"]["passed"], v["meta"]["qc"]["checks"]


def test_shots_are_as_long_as_the_performance(client, fakes, drain):
    p = ready(client); j = go(client, p); drain(); pl = PL.PR.load_json(f"projects/{p['id']}/jobs/{j}/plan.json")
    for c in pl["clips"]:
        for l in c["lines"].values():
            assert l["at"] + l["seconds"] <= c["frames"] / pl["fps"]


def _film(client, drain, p, **part):
    """Change one page's settings, make the film, and measure its stems (5.1 power per channel) and picture."""
    import subprocess

    import numpy as np

    from studiovoice.pipeline import blobs
    r = client.put(f"/api/projects/{p['id']}", json=part); assert r.status_code == 200, r.text; j = go(client, p, stems=True, quality="draft"); drain(); d = client.get(f"/api/jobs/{j}").json(); assert d["status"] == "done", d["error"]
    m = [x for x in client.get(f"/api/projects/{p['id']}/media").json() if x["meta"].get("job") == j]; stems = {}
    for x in m:
        if x["kind"] == "audio":
            f = blobs().path(x["key"]); a = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32).reshape(-1, 6)
            stems[next(k for k in ("dialogue", "music", "effects") if k in x["name"] or k in x["meta"].get("label", "").lower())] = a
    f = blobs().path(next(x for x in m if x["kind"] == "video")["key"]); px = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(f), "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout, np.uint8).reshape(-1, 3).astype(float)
    return stems, px


def test_sound_and_colour_settings_change_the_finished_film(client, fakes, drain):
    import numpy as np
    p = ready(client, edit={"opening_title": ""}); base = client.get(f"/api/projects/{p['id']}").json()["sound"]; rms = lambda a: float(np.sqrt((a.astype(float) ** 2).mean()))
    a, pa = _film(client, drain, p)
    assert rms(a["music"]) > 1e-4 and rms(a["effects"]) > 1e-4 and rms(a["dialogue"]) > 1e-3
    b, pb = _film(client, drain, p, sound={**base, "music": False, "ambience": False, "foley": False, "cues": [{"source": "builtin:thunder", "name": "Thunder", "bus": "effects", "start": .5, "gain": -6, "azimuth": 110}]}, edit={"opening_title": "", "adjust": {"exposure": .6, "saturation": -1}})
    assert rms(b["music"]) < 1e-6; ch = [rms(b["effects"][:, i]) for i in range(6)]; assert ch[5] > 5 * max(ch[0], ch[1], ch[4], 1e-9)       # only the placed sound is left, in the right surround
    assert pb.mean() > pa.mean() + 8 and np.ptp(pb, axis=1).mean() < .35 * np.ptp(pa, axis=1).mean()                                           # brighter, and drained of colour
    c, _ = _film(client, drain, p, sound={**base, "music_gain": 10, "dialogue_gain": -10}); assert rms(c["music"]) / rms(c["dialogue"]) > 4 * rms(a["music"]) / rms(a["dialogue"])


def test_photoreal_film_with_a_stand_in_provider(client, fakes, drain, monkeypatch, tmp_path):
    """Casting, frame approval, lip-synced film and a second screen shape. Only the paid models are replaced."""
    import json
    import subprocess

    import cv2
    import httpx
    import numpy as np

    from studiovoice.engines import ai
    p = ready(client, edit={"opening_title": ""}); url = f"/api/projects/{p['id']}"; job = lambda kind, **o: client.post(f"{url}/jobs", json={"kind": kind, "options": {"look": "ai", **o}}); movie = {"quality": "draft", "resolution": "720p", "aspects": ["2.39"], "companion": False}
    assert "provider key" in job("movie", **movie).text
    client.put("/api/settings/keys/ai_video", json={"value": "not-a-real-key"}); client.put("/api/settings", json={"ai_budget_usd": .1}); assert "monthly limit" in job("movie", **movie).text
    client.put("/api/settings", json={"ai_budget_usd": 50}); assert "Choose a photoreal face" in job("movie", **movie).text and "Choose a photoreal face" in job("previews").text
    clip = tmp_path / "m.mp4"; subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=20", "-pix_fmt", "yuv420p", str(clip)], check=True); picture = lambda n: cv2.imencode(".png", np.random.default_rng(n).integers(0, 255, (768, 1376, 3), np.uint8))[1].tobytes(); asked = []; made = iter(range(1, 999))

    def server(q):
        if q.method == "POST":
            kind = "image" if "nano-banana" in q.url.path else "lips" if "lip-sync" in q.url.path else "motion"; asked.append((kind, json.loads(q.content))); return httpx.Response(200, json={"status_url": "https://queue.fal.run/s", "response_url": f"https://queue.fal.run/r/{kind}"})
        if q.url.path == "/s":
            return httpx.Response(200, json={"status": "COMPLETED"})
        if q.url.path.startswith("/r/"):
            return httpx.Response(200, json={"images": [{"url": "https://x.test/i.png"}]} if q.url.path.endswith("image") else {"video": {"url": "https://x.test/v.mp4"}})
        return httpx.Response(200, content=picture(next(made)) if q.url.path == "/i.png" else clip.read_bytes())
    real = ai.queue; monkeypatch.setattr(ai, "queue", lambda *a, **k: real(*a, **{**k, "client": httpx.Client(transport=httpx.MockTransport(server)), "poll": 0}))

    def run(r):
        assert r.status_code == 202, r.text; asked.clear(); drain(); d = client.get(f"/api/jobs/{r.json()['id']}").json(); assert d["status"] == "done", d["error"]; return d
    for c in client.get(url).json()["characters"]:
        run(job("portrait", character=c["id"], count=2)); assert [k for k, _ in asked] == ["image"] * 2 and str(c["age"]) in asked[0][1]["prompt"]
    photos = {m["meta"]["character"]: m for m in client.get(f"{url}/media").json() if m["meta"].get("role") == "photo"}; cast = [{**c, "photo": {"media": photos[c["id"]]["id"], "key": photos[c["id"]]["key"]}} for c in client.get(url).json()["characters"]]
    assert client.put(url, json={"characters": cast, "master": {**p["master"], **movie, "look": "ai"}}).status_code == 200; assert client.delete(f"/api/media/{next(iter(photos.values()))['id']}").status_code == 409
    shots = [h for s in p["storyboard"]["scenes"] for h in s["shots"]]; run(job("previews")); assert [k for k, _ in asked] == ["image"] * len(shots) and all(len(b["image_urls"]) >= 1 for _, b in asked); frames = client.get(f"{url}/previews").json(); assert len(frames) == len(shots)
    run(job("previews")); assert not asked                                                                                # approved frames are not bought twice
    client.patch(f"{url}/shots/{shots[1]['id']}", json={"changes": {"take": 1}}); run(job("previews", shots=[shots[1]["id"]])); assert len(asked) == 1 and client.get(f"{url}/previews").json()[shots[1]["id"]] != frames[shots[1]["id"]]
    run(job("movie", **movie)); kinds = [k for k, _ in asked]; talk = [h for h in shots if ai.route(h, "fal_ltx25_fast") == "h3"]; assert talk and kinds.count("lips") == len(talk) and kinds.count("motion") == len(shots) - len(talk) and "image" not in kinds
    v = [x for x in client.get(f"{url}/media").json() if x["kind"] == "video"]; assert v and all(x["meta"]["qc"]["passed"] for x in v), [c for x in v for c in x["meta"]["qc"]["checks"] if not c["ok"]]
    spent = client.get("/api/status").json()["ai_spent_usd"]; run(job("movie", **{**movie, "codec": "hevc"})); assert not asked and client.get("/api/status").json()["ai_spent_usd"] == spent
    run(job("still", shot=shots[0]["id"], aspects=["1.43"], resolution="1080p", format="jpg")); assert [k for k, _ in asked] == ["image"] and any(m["meta"].get("aspect") == "1.43" and m["meta"]["height"] == 1080 for m in client.get(f"{url}/media").json())
    client.put("/api/settings", json={"ai_budget_usd": spent + .3}); r = client.get(f"{url}").json(); assert r["characters"][0]["photo"]


def test_film_from_uploaded_artwork(client, fakes, drain, tmp_path):
    import cv2
    import numpy as np
    p = ready(client, edit={"opening_title": ""}); art = tmp_path / "art.png"; cv2.imwrite(str(art), np.random.default_rng(1).integers(0, 255, (900, 1500, 3), np.uint8)); body = {"kind": "movie", "options": {"look": "artwork", "quality": "draft", "aspects": ["1.43"]}}
    r = client.post(f"/api/projects/{p['id']}/jobs", json=body); assert r.status_code >= 400 and "artwork" in r.text                         # refuses until every scene has a picture
    m = client.post(f"/api/projects/{p['id']}/media", data={"kind": "image"}, files={"file": ("art.png", art.read_bytes(), "image/png")}).json()
    for s in p["storyboard"]["scenes"]:
        assert client.patch(f"/api/projects/{p['id']}/scenes/{s['id']}", json={"changes": {"artwork": m["key"]}}).status_code == 200
    r = client.post(f"/api/projects/{p['id']}/jobs", json=body); assert r.status_code == 202, r.text; drain(); d = client.get(f"/api/jobs/{r.json()['id']}").json(); assert d["status"] == "done", d["error"]
    v = [x for x in client.get(f"/api/projects/{p['id']}/media").json() if x["kind"] == "video"]; assert v and all(x["meta"]["qc"]["passed"] for x in v)


def test_other_jobs(client, fakes, drain):
    p = ready(client); go2 = lambda k, **o: client.post(f"/api/projects/{p['id']}/jobs", json={"kind": k, "options": o}).json()["id"]; h = p["storyboard"]["scenes"][0]["shots"][0]["id"]; c = p["characters"][0]["id"]; js = [go2("audio", pause_ms=250), go2("previews"), go2("still", shot=h, aspects=["1.43"], resolution="1080p", format="jpg"), go2("portrait", character=c, count=3, vary=True)]; drain(); assert [client.get(f"/api/jobs/{j}").json()["status"] for j in js] == ["done"] * 4
    s = next(m for m in client.get(f"/api/projects/{p['id']}/media").json() if m["meta"].get("role") == "still"); assert (s["meta"]["width"], s["meta"]["height"]) == (1544, 1080); u = client.get(f"/api/projects/{p['id']}/previews").json(); assert len(u) == p["storyboard"]["shot_count"] and client.get(u[h]).headers["content-type"] == "image/jpeg"


def test_daily_limit_pauses_rendering(client, fakes, env):
    from studiovoice import worker
    import time
    p = ready(client); go(client, p); env.daily_render_minutes = 1; db().put("usage", "render-" + time.strftime("%Y-%m-%d"), {"minutes": 2}); stop = threading.Event()
    while worker.run_one("w", stop, ("cpu", "render")):
        pass
    assert fakes["render"] == 0 and db().query("tasks", status="queued", stage="shots")


def test_ninety_two_scenes_thirty_characters(client, fakes, drain, monkeypatch):
    """The manual's stress fixture, with failures injected, through to a checked master."""
    names = [f"PERSON{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(30)]; places = ["INT. HOUSE", "EXT. CITY STREET", "INT. OFFICE", "EXT. VILLAGE", "INT. CAFE", "EXT. BEACH"]; t = ""
    for s in range(92):
        a, b = names[s % 30], names[(s * 7 + 1) % 30]; t += f"{places[s % 6]} {s} - {'NIGHT' if s % 3 else 'DAY'}\n\n{a} ({20 + s % 50}) waits for {b}.\n\n{a}\nLine number {s} is spoken now.\n\n{b}\n({'angry' if s % 4 == 0 else 'softly'})\n{'నేను వస్తాను' if s % 5 == 0 else 'I will answer you.'}\n\n"
    p = film(client, t); assert len(p["storyboard"]["scenes"]) == 92 and len(p["characters"]) == 30; said = [d for s in p["storyboard"]["scenes"] for h in s["shots"] for d in h["dialogue"]]; assert len(said) == 184
    fakes["fail"]["*"] = 2; real = PL.do_sound; hit = []

    def flaky(c):
        if c.task["ref"]["run"] == 40 and not hit:
            hit.append(1); raise OSError("storage timeout")
        real(c)
    monkeypatch.setitem(PL.HANDLERS, "sound", flaky); monkeypatch.setattr(PL, "timeline", lambda b, e, f=PL.timeline: [(s, {**h, "seconds": min(h["seconds"], 1.0)}) for s, h in f(b, e)])
    j = go(client, p, subtitles=[], quality="draft"); drain(); d = client.get(f"/api/jobs/{j}?details=true").json(); assert d["status"] == "done", d["error"]; shots = [x for x in d["tasks"] if x["stage"] == "shots"]; assert len(shots) == p["storyboard"]["shot_count"] and all(x["status"] == "done" for x in d["tasks"]) and fakes["render"] <= len(shots) + 2 and hit
    v = [m for m in client.get(f"/api/projects/{p['id']}/media").json() if m["kind"] == "video"]; assert len(v) == 1 and v[0]["meta"]["qc"]["passed"], [c for c in v[0]["meta"]["qc"]["checks"] if not c["ok"]]; assert blender3d.VERSION
