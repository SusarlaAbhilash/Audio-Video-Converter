import numpy as np
import pytest

from studiovoice.audio import mix, score, synth


def test_meter_matches_itu_reference():
    t = np.arange(48000 * 5) / 48000; x = np.zeros((len(t), 2)); x[:, 0] = np.sin(2 * np.pi * 997 * t); assert mix.loudness(mix.blocks(x)) == pytest.approx(-3.01, abs=.05)


def test_panning_is_constant_power_and_lands_on_speakers():
    for a in range(-180, 181, 5):
        assert (mix.pan_gains(a) ** 2).sum() == pytest.approx(1)
    assert mix.pan_gains(0)[mix.C] == 1 and mix.pan_gains(-30)[mix.L] == pytest.approx(1) and mix.pan_gains(110)[mix.RS] == pytest.approx(1)
    assert mix.pan_gains(180)[mix.LS] == pytest.approx(mix.pan_gains(180)[mix.RS])


def test_limiter_holds_true_peak():
    x = np.random.default_rng(0).normal(0, .6, (48000 * 3, 6)).astype(np.float32); assert mix.true_peak(mix.limit(x, -2)) <= -2


def test_music_ducks_under_dialogue():
    n = 48000 * 4; d = np.zeros((n, 6), np.float32); d[48000:96000, mix.C] = .2; m = np.full((n, 6), .1, np.float32); y = mix.duck(m, d); assert y[72000, 0] < y[1000, 0] * .5


def test_ambience_is_real_surround():
    x = synth.ambience("sea", "DAY", "", 4, 1); assert x.shape == (192000, 4) and abs(np.corrcoef(x[:, 0], x[:, 2])[0, 1]) < .3


def test_score_length_and_determinism():
    a, b = score.compose("sad", 7.3, 5), score.compose("sad", 7.3, 5); assert len(a) == int(7.3 * 48000) and np.array_equal(a, b) and not np.isnan(a).any()


def test_phoneme_timing_and_visemes():
    from studiovoice.speech import align, espeak
    x, sr, ph = espeak.synth("Baba, mama, papa.", "en-us", 140); v = align.visemes(x, sr, "Baba, mama, papa.", "en"); assert sum(c[2] == "PP" for c in v) >= 5 and sum(c[2] == "AA" for c in v) >= 3 and all(a[0] <= b[0] + .05 for a, b in zip(v, v[1:]))
    y = np.interp(np.arange(0, len(x), .8), np.arange(len(x)), x).astype(np.float32); w = align.visemes(y, sr, "Baba, mama, papa.", "en")   # a slower performance stretches the timeline
    assert w[-1][1] > v[-1][1] * 1.1


def test_telugu_phonemes():
    from studiovoice.speech import espeak
    assert "aː" in espeak.ipa("నాన్న", "te")


def test_lexicon():
    from studiovoice.speech import lexicon
    assert lexicon.apply("Nila met Nilaya", [{"word": "nila", "spoken": "Neela", "language": "all"}], "en") == "Neela met Nilaya"


def test_providers_send_the_documented_requests():
    import base64
    import io

    import httpx
    import soundfile as sf

    from studiovoice.master import subtitles as S
    from studiovoice.speech import voices as V
    seen = []

    def server(r):
        import json
        b = json.loads(r.content); seen.append((str(r.url), r.headers.get("api-subscription-key"), b))
        if r.url.path == "/translate":
            return httpx.Response(200, json={"translated_text": "అనువాదం"})
        f = io.BytesIO(); sf.write(f, np.sin(np.arange(48000) / 20) * .3, 48000, format="WAV"); return httpx.Response(200, json={"audios": [base64.b64encode(f.getvalue()).decode()]})
    c = httpx.Client(transport=httpx.MockTransport(server)); x, sr = V.speak("నమస్కారం", "sarvam:priya", "te", "happy", key="k", client=c); assert sr == 48000 and len(x) > 1000
    url, key, b = seen[0]; assert url == "https://api.sarvam.ai/text-to-speech" and key == "k" and b["language_code"] == "te-IN" and b["model"] == "bulbul:v3" and .5 <= b["pace"] <= 2
    store = {}; get = lambda t, s, g: store.get((t, g)); put = lambda t, s, g, r: store.update({(t, g): r})
    assert S.translate(["Hello", "హలో", "Hello"], ["en", "te", "en"], "te", "k", get, put, c) == ["అనువాదం", "హలో", "అనువాదం"] and len(seen) == 2    # repeated line is free
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={})))
    with pytest.raises(V.ProviderError, match="rejected"):
        S.translate(["Hi"], ["en"], "te", "k", lambda *a: None, put, bad)
    with pytest.raises(V.ProviderError, match="API key"):
        S.translate(["Hi"], ["en"], "te", "", lambda *a: None, put)


def test_voice_language_mismatch_is_refused():
    from studiovoice.speech import voices as V
    with pytest.raises(ValueError, match="cannot speak"):
        V.speak("x", "kokoro:af_heart", "te")
