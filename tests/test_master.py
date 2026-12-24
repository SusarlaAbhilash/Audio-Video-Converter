import itertools

import numpy as np
import pytest

from studiovoice.master import media as MD
from studiovoice.master import profile as P
from studiovoice.master import subtitles as S


def test_every_combination_is_an_even_exact_raster():
    for r, a in itertools.product(P.RESOLUTIONS, P.ASPECTS):
        w, h = P.raster(r, a); assert w % 2 == h % 2 == 0 and w / h == pytest.approx(P.ASPECTS[a][1], rel=.006)
    assert P.raster("2k_dci", "1.90") == (2048, 1080) and P.raster("4k_dci", "2.39") == (4096, 1716) and P.raster("4k_uhd", "16:9") == (3840, 2160)


def test_bad_choices_are_refused_not_replaced():
    for bad in ({"fps": 48}, {"aspects": []}, {"aspects": ["7:3"]}, {"codec": "av2"}, {"audio": "atmos"}, {"fit": "stretch"}, {"resolution": "8k"}):
        with pytest.raises(ValueError):
            P.normalize(bad)
    assert [o["aspect"] for o in P.normalize({"aspects": ["1.43"]})["outputs"]] == ["1.43", "16:9"]


def test_wider_and_taller_gates_reveal_more_without_changing_scale():
    from studiovoice.blender import camera_math as cam
    x0, y0 = cam.gate_fov(35, 16 / 9); x1, y1 = cam.gate_fov(35, 2.39); x2, y2 = cam.gate_fov(35, 1.43); assert y1 == pytest.approx(y0) and x1 > x0 * 1.3 and x2 == pytest.approx(x0) and y2 > y0 * 1.2


@pytest.mark.parametrize("codec,audio,fps,aspect", [("h264", "stereo_aac", 24, "16:9"), ("h264", "dual_ac3", 60, "2.39"), ("hevc", "surround_ac3", 24, "1.43"), ("hevc", "wav_master", 25, "1.90"), ("h264", "surround_ac3", 30, "9:16")])
def test_real_encodes_pass_quality_control(tmp_path, codec, audio, fps, aspect):
    import soundfile as sf
    p = P.normalize({"codec": codec, "audio": audio, "fps": fps, "aspects": [aspect], "companion": False}); o = p["outputs"][0]; w, h = o["width"], o["height"]; src = tmp_path / "s.mp4"; MD.run([*MD.FF, "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={fps}:d=2", "-c:v", "libx264", "-preset", "ultrafast", src]); enc = P.encoder(p, fps); a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    MD.segment(src, 0, fps, w, h, fps, "fit", fps, P.grade_filter("cinematic", {"vignette": 1}), enc, a); MD.dissolve(src, 0, src, fps, fps // 2, w, h, fps, "fit", fps, fps, [], [], enc, b); pic = tmp_path / "p.mp4"; MD.concat([a, b], pic); n = int(48000 * 1.5); x = np.random.default_rng(0).normal(0, .05, (n, 6)); sf.write(tmp_path / "6.wav", x, 48000, subtype="PCM_24"); sf.write(tmp_path / "2.wav", x[:, :2], 48000, subtype="PCM_24"); srt = tmp_path / "te.srt"; srt.write_text(S.srt([(0.1, 1.0, "నమస్కారం")]), encoding="utf-8")
    out = tmp_path / "m.mp4"; MD.mux(pic, [(tmp_path / f"{t['channels']}.wav", t["codec"], t["channels"], t["bitrate"], "x", -23) for t in p["tracks"]], [(srt, "tel", "Telugu")], {"title": "t"}, out); q = MD.qc(out, {"width": w, "height": h, "codec": codec, "fps": fps, "tracks": p["tracks"], "subtitles": ["tel"], "seconds": (fps + fps // 2) / fps, "loudness": -23, "loudness_mode": "none", "peak": -1})
    assert q["passed"], [c for c in q["checks"] if not c["ok"]]


def test_quality_control_catches_a_wrong_file(tmp_path):
    f = tmp_path / "x.mp4"; MD.run([*MD.FF, "-f", "lavfi", "-i", "color=black:s=640x360:r=24:d=5", "-f", "lavfi", "-i", "sine=d=5", "-shortest", f]); q = MD.qc(f, {"width": 1280, "height": 720, "codec": "hevc", "fps": 24, "tracks": [{"codec": "ac3", "channels": 6, "bitrate": 640000}], "subtitles": ["tel"], "seconds": 9, "loudness": -14, "loudness_mode": "programme", "peak": -1})
    bad = {c["name"] for c in q["checks"] if not c["ok"]}; assert not q["passed"] and {"Picture size", "Video codec", "Subtitle tracks", "Running time", "Unexpected black"} <= bad


def test_subtitles_never_overlap_and_wrap():
    lines = [{"id": str(i), "start": i * 1.0, "end": i * 1.0 + .9} for i in range(6)]; c = S.cues(lines, {str(i): "word " * (3 + i * 5) for i in range(6)}, 7); assert all(a[1] <= b[0] for a, b in zip(c, c[1:])) and all(max(map(len, x[2].split("\n"))) <= 46 and x[2].count("\n") <= 1 for x in c)


def test_indic_text_styles_have_no_letter_spacing():
    """Letter-spacing makes libass break Telugu conjuncts apart (seen on a real title card)."""
    for l in MD.ass([(0, 1, "చివరి ఉత్తరం", "Title")], 1280, 720).splitlines():
        if l.startswith("Style:"):
            assert l.split(",")[13] == "0"


def test_multiplane_reveals_artwork_or_refuses(tmp_path):
    import cv2

    from studiovoice.engines import multiplane as M
    art = tmp_path / "a.png"; im = np.zeros((1600, 2400, 3), np.uint8); im[..., 0] = np.linspace(0, 255, 2400)[None]; im[..., 1] = np.linspace(0, 255, 1600)[:, None]; cv2.imwrite(str(art), im); base = {"width": 640, "height": 360, "fps": 24, "seconds": .1, "aspect": 16 / 9, "cast": [], "shot": {"size": "wide", "move": "static"}, "artwork_key": "a", "weather": "rain"}
    M.frames(base, tmp_path / "o", lambda k: art); M.frames({**base, "width": 516, "height": 360, "aspect": 1.43}, tmp_path / "t", lambda k: art); a, b = cv2.imread(str(tmp_path / "o/f000001.png")), cv2.imread(str(tmp_path / "t/f000001.png")); assert int(b[8, 258, 1]) - int(b[-8, 258, 1]) < int(a[8, 320, 1]) - int(a[-8, 320, 1])      # taller window sees a longer gradient
    with pytest.raises(M.ArtworkError, match="too small"):
        M.frames({**base, "width": 8000, "height": 4500}, tmp_path / "z", lambda k: art)


def test_character_pictures_are_separated_cleanly_or_refused(tmp_path):
    """The old automatic cut-out kept slabs of wall around the actor and removed her lips."""
    import cv2

    from studiovoice.engines import multiplane as M
    im = np.full((600, 400, 3), (200, 210, 205), np.uint8); cv2.ellipse(im, (200, 150), (70, 90), 0, 0, 360, (90, 120, 180), -1); cv2.rectangle(im, (90, 230), (310, 600), (40, 40, 190), -1); cv2.ellipse(im, (200, 190), (22, 9), 0, 0, 360, (200, 210, 205), -1)
    f = tmp_path / "plain.png"; cv2.imwrite(str(f), im); a = M.cutout(f); y0 = 60; assert a.shape[1] < 235 and M.cropped(a) and a[190 - y0, a.shape[1] // 2, 3] > 250        # the backdrop-coloured mouth stays
    rng = np.random.default_rng(1); busy = cv2.resize(rng.integers(0, 255, (12, 8, 3), np.uint8), (400, 600)); busy[230:, 90:310] = (40, 40, 190); cv2.imwrite(str(f), busy)
    with pytest.raises(M.ArtworkError, match="busy background"):
        M.cutout(f)


def test_ai_routes_speech_to_a_model_that_hears_it():
    from studiovoice.engines import ai
    say = lambda who, ext=None: {"speaker": who, "extension": ext}; h = {"size": "medium_close", "cast": ["NILA", "ARJUN"], "over": "ARJUN", "subject": "NILA", "dialogue": [say("NILA")]}
    assert ai.route(h, "fal_ltx25_fast") == "h3" and ai.route(h, "fal_seedance26") == "own" and ai.staged(h, "fal_ltx25_fast")["cast"] == ["NILA"] and ai.staged(h, "fal_seedance26") is h
    assert ai.route({**h, "dialogue": [say("NILA", "V.O.")]}, "fal_ltx25_fast") == "motion" and ai.route({**h, "size": "wide"}, "fal_ltx25_fast") == "motion"
    two = {**h, "dialogue": [say("NILA"), say("ARJUN")]}; assert ai.problem(two, "fal_ltx25_fast") and not ai.problem(two, "fal_seedance26")
    assert ai.cost(h, 4, 1080, "fal_ltx25_fast") == pytest.approx(.08 + 5.1 * .16) and ai.cost({**h, "dialogue": []}, 4, 1080, "fal_ltx25_fast") == pytest.approx(.08 + 6 * .13)


def test_ai_provider_contract(tmp_path):
    import json

    import httpx

    from studiovoice.engines import ai
    from studiovoice.speech.voices import ProviderError
    img = tmp_path / "i.jpg"; img.write_bytes(b"x"); log = []

    def server(r):
        log.append(r)
        if r.method == "POST":
            return httpx.Response(200, json={"status_url": "https://queue.fal.run/s", "response_url": "https://queue.fal.run/r"})
        return httpx.Response(200, json={"status": "COMPLETED"}) if r.url.path == "/s" else httpx.Response(200, json={"video": {"url": "https://x.test/v.mp4"}}) if r.url.path == "/r" else httpx.Response(200, content=b"mp4")
    c = httpx.Client(transport=httpx.MockTransport(server)); ai.animate("fal_ltx25_fast", "KEY", "", img, "p", 6.5, 1080, 24, "push_in", tmp_path / "o.mp4", client=c, poll=0); b = json.loads(log[0].content)
    assert log[0].headers["authorization"] == "Key KEY" and b["duration"] == 8 and b["resolution"] == "1080p" and b["camera_motion"] == "dolly_in" and b["generate_audio"] is False and (tmp_path / "o.mp4").read_bytes() == b"mp4"
    mp3 = tmp_path / "v.mp3"; mp3.write_bytes(b"a"); log.clear(); ai.animate("fal_ltx25_fast", "KEY", "", img, "p", 6.5, 720, 24, "static", tmp_path / "o.mp4", (), mp3, "h3", client=c, poll=0); b = json.loads(log[0].content)
    assert log[0].url.path == "/minimax/h3-max/lip-sync/image-to-video" and b["resolution"] == "768P" and b["audio_url"].startswith("data:audio/mpeg;base64,") and b["image_url"].startswith("data:image/jpeg")
    log.clear(); ai.animate("fal_seedance26", "KEY", "", img, "p", 6.5, 2160, 24, "static", tmp_path / "o.mp4", [img], mp3, "own", client=c, poll=0); b = json.loads(log[0].content); assert b["duration"] == "7" and b["resolution"] == "4k" and len(b["image_urls"]) == 2 and len(b["audio_urls"]) == 1
    with pytest.raises(ProviderError, match="up to"):
        ai.clip_seconds(15, "fal_ltx25_pro", 1080)
