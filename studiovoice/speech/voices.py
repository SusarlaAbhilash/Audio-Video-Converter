"""Voice catalogue and the three speech engines (Sarvam, Kokoro, eSpeak) behind one call."""
from __future__ import annotations

import base64
import io
import re
import threading

import numpy as np

from ..config import settings
from . import espeak
from .align import LANG

EN, HI = ["en"], ["hi"]
KOKORO = [("af_heart", "Heart", "female", "Warm, natural lead"), ("af_bella", "Bella", "female", "Bright, expressive"), ("af_nicole", "Nicole", "female", "Soft, close-mic"), ("af_sarah", "Sarah", "female", "Clear, mature"), ("af_sky", "Sky", "female", "Young, light"),
          ("bf_emma", "Emma", "female", "British, composed"), ("bf_isabella", "Isabella", "female", "British, elegant"), ("am_michael", "Michael", "male", "Grounded lead"), ("am_fenrir", "Fenrir", "male", "Intense"), ("am_puck", "Puck", "male", "Lively, young"),
          ("am_onyx", "Onyx", "male", "Deep, older"), ("bm_george", "George", "male", "British, mature"), ("bm_fable", "Fable", "male", "British, storyteller"), ("bm_lewis", "Lewis", "male", "British, gravelly")]
KOKORO_IN = [("hf_alpha", "Alpha", "female"), ("hf_beta", "Beta", "female"), ("hm_omega", "Omega", "male"), ("hm_psi", "Psi", "male")]
SARVAM = {"female": "ritu priya neha pooja simran kavya ishita shreya roopa tanya shruti suhani kavitha rupali", "male": "shubh aditya rahul rohan amit dev ratan varun manan sumit kabir aayan ashutosh advait anand tarun sunny mani gokul vijay mohit rehan soham"}
SARVAM_LANGS = ["en", "hi", "bn", "ta", "te", "kn", "ml", "mr", "gu", "pa", "od"]


def catalogue() -> list[dict]:
    out = []
    for g, names in SARVAM.items():
        for n in names.split():
            out.append({"id": f"sarvam:{n}", "name": n.title(), "gender": g, "engine": "sarvam", "languages": SARVAM_LANGS, "quality": "studio", "note": "Sarvam Bulbul v3 · needs your API key"})
    for i, n, g, d in KOKORO:
        out.append({"id": f"kokoro:{i}", "name": n, "gender": g, "engine": "kokoro", "languages": EN, "quality": "studio", "note": d + " · runs on your server"})
    for i, n, g in KOKORO_IN:
        out.append({"id": f"kokoro:{i}", "name": n, "gender": g, "engine": "kokoro", "languages": ["hi"], "quality": "studio", "note": "Hindi · runs on your server"})
        out.append({"id": f"kokoro:{i}:te", "name": f"{n} (Telugu)", "gender": g, "engine": "kokoro", "languages": ["te"], "quality": "draft", "note": "Hindi-trained voice reading Telugu phonemes: accented, for drafts"})
    for g, var in (("female", "f3"), ("male", "m3")):
        out.append({"id": f"espeak:{var}", "name": f"Guide {g}", "gender": g, "engine": "espeak", "languages": sorted(LANG), "quality": "guide", "note": "Robotic timing guide only"})
    return out


def get(voice_id: str) -> dict:
    v = next((v for v in catalogue() if v["id"] == voice_id), None)
    if not v:
        raise ValueError(f"Unknown voice “{voice_id}”.")
    return v


def default_voice(gender: str, lang: str, index: int, age: int = 30, sarvam=False) -> str:
    if sarvam and lang in SARVAM_LANGS and lang != "en":
        pool = SARVAM["female" if gender == "female" else "male"].split(); return "sarvam:" + pool[index % len(pool)]
    g = "female" if gender == "female" else "male"
    if lang == "en":
        pref = {"female": ["af_heart", "bf_emma", "af_bella", "af_sarah", "bf_isabella", "af_nicole", "af_sky"], "male": ["am_michael", "am_puck", "am_fenrir", "bm_lewis", "bm_george", "am_onyx", "bm_fable"]}[g]
        if age >= 55:
            pref = {"female": ["af_sarah", "bf_isabella"], "male": ["bm_george", "am_onyx", "bm_lewis"]}[g]
        return "kokoro:" + pref[index % len(pref)]
    if lang in ("te", "hi"):
        pool = [i for i, _, s in KOKORO_IN if s == g]; return f"kokoro:{pool[index % len(pool)]}" + (":te" if lang == "te" else "")
    return "espeak:" + ("f3" if g == "female" else "m3")


class Kokoro:
    """Kokoro-82M v1.0 (Apache-2.0) run directly on ONNX Runtime."""
    _one, _lock = None, threading.Lock()

    @classmethod
    def load(cls):
        with cls._lock:
            if cls._one is None:
                cls._one = cls()
            return cls._one

    @staticmethod
    def directory():
        d = settings().model_dir / "kokoro-multi-lang-v1_0"
        return d if (d / "model.onnx").exists() else None

    def __init__(self):
        import onnxruntime as ort
        d = self.directory()
        if not d:
            raise RuntimeError("The Kokoro voice model is not installed. Run: python tools/fetch_models.py")
        o = ort.SessionOptions(); o.intra_op_num_threads = 0
        self.s = ort.InferenceSession(str(d / "model.onnx"), o, providers=["CPUExecutionProvider"])
        self.tok = {}
        for line in (d / "tokens.txt").read_text(encoding="utf-8").splitlines():
            sym, i = line.rsplit(" ", 1); self.tok[sym if sym else " "] = int(i)
        meta = self.s.get_modelmeta().custom_metadata_map
        names = (meta.get("speaker_names") or meta.get("speakers") or meta.get("id2speaker") or "")
        order = re.findall(r"[abefhijpz][fm]_[a-z]+", names)
        self.ids = {n: k for k, n in enumerate(dict.fromkeys(order))}
        raw = np.fromfile(d / "voices.bin", np.float32); self.styles = raw.reshape(-1, 510, 256)
        if len(self.ids) != len(self.styles):
            raise RuntimeError("Kokoro voice table does not match the model")

    MAP = {"ʈ": "t", "ɖ": "d", "ɳ": "n", "ɭ": "l", "ʋ": "v", "ɽ": "ɾ", "ʰ": "h", "ʱ": "h", "ɡ": "ɡ", "g": "ɡ", "ɐ": "ʌ", "ä": "a", "ɛː": "ɛ", "ɫ": "l", "ʂ": "ʃ", "ɻ": "ɹ", "r": "ɾ", "t͡ʃ": "ʧ", "d͡ʒ": "ʤ", "tʃ": "ʧ", "dʒ": "ʤ", "c": "ʧ", "ɟ": "ʤ"}

    def tokens(self, text, lang, british=False):
        ph = espeak.ipa(text, "en-gb" if british else LANG[lang])
        if lang == "en":
            for a, b in (("ɚ", "əɹ"), ("ɐ", "ə"), ("ʲ", "j"), ("r", "ɹ"), ("x", "k"), ("ɬ", "l"), ("tʃ", "ʧ"), ("dʒ", "ʤ"), ("eɪ", "A"), ("aɪ", "I"), ("ɔɪ", "Y"), ("oʊ", "O"), ("əʊ", "Q"), ("aʊ", "W"), ("n̩", "ᵊn"), ("̩", "")):
                ph = ph.replace(a, b)
        else:
            for a, b in self.MAP.items():
                if a not in self.tok or a in ("tʃ", "dʒ", "t͡ʃ", "d͡ʒ", "c", "ɟ"):
                    ph = ph.replace(a, b)
        return [self.tok[c] for c in ph if c in self.tok][:508]

    def __call__(self, text, voice, lang, speed=1.0):
        out = []
        for part in split(text, 260):
            ids = self.tokens(part, lang, voice[0] == "b")
            if not ids:
                continue
            style = self.styles[self.ids[voice], min(len(ids), 509)][None]
            feed = {}
            for i in self.s.get_inputs():
                if i.name in ("tokens", "input_ids"):
                    feed[i.name] = np.array([[0, *ids, 0]], np.int64)
                elif i.name in ("style", "ref_s"):
                    feed[i.name] = style.astype(np.float32)
                elif i.name == "speed":
                    feed[i.name] = np.array([speed], np.float32)
            wav = np.asarray(self.s.run(None, feed)[0]).squeeze().astype(np.float32)
            out += [wav, np.zeros(int(24000 * .12), np.float32)]
        if not out:
            raise ValueError("Nothing to speak in this line.")
        return np.concatenate(out[:-1]), 24000


def split(text: str, limit: int) -> list[str]:
    out = [""]
    for p in re.split(r"(?<=[.!?।,;:])\s+", text.strip()):
        while len(p) > limit:
            cut = p.rfind(" ", 0, limit); cut = cut if cut > 0 else limit
            out.append(p[:cut]); p = p[cut:].strip()
        if len(out[-1]) + len(p) + 1 <= limit:
            out[-1] = (out[-1] + " " + p).strip()
        else:
            out.append(p)
    return [p for p in out if p]


def wav_bytes_to_float(b: bytes):
    import soundfile as sf
    x, sr = sf.read(io.BytesIO(b), dtype="float32", always_2d=True)
    return x.mean(1), sr


class ProviderError(RuntimeError):
    """A paid or remote provider refused the request; the message is safe to show the owner."""

    def __init__(self, message, retryable=False):
        super().__init__(message); self.retryable = retryable


def sarvam_tts(text, speaker, lang, key, pace=1.0, temperature=.6, client=None):
    import httpx
    if not key:
        raise ProviderError("This voice needs your Sarvam API key. Add it in Settings.")
    c = client or httpx.Client(timeout=90); out = []
    for part in split(text, 2400):
        r = c.post("https://api.sarvam.ai/text-to-speech", headers={"api-subscription-key": key},
                   json={"text": part, "language_code": f"{lang}-IN", "model": "bulbul:v3", "speaker": speaker, "pace": round(float(np.clip(pace, .5, 2)), 2), "temperature": temperature, "speech_sample_rate": 48000})
        if r.status_code != 200:
            msg = {402: "Your Sarvam account is out of credits.", 403: "Sarvam rejected the API key.", 401: "Sarvam rejected the API key.", 429: "Sarvam is rate-limiting requests."}.get(r.status_code, f"Sarvam speech failed (HTTP {r.status_code}).")
            raise ProviderError(msg, r.status_code == 429 or r.status_code >= 500)
        out += [wav_bytes_to_float(base64.b64decode(a)) for a in r.json()["audios"]]
    return np.concatenate([a for a, _ in out]), out[0][1]


DELIVERY = {"sad": (.90, -1.5), "cry": (.86, -1), "angry": (1.07, 2.5), "fear": (1.10, 0), "happy": (1.04, .5), "laugh": (1.05, 1), "surprise": (1.06, 1), "thoughtful": (.92, -.5)}


def speak(text: str, voice_id: str, lang: str, emotion="neutral", speed=1.0, key="", client=None) -> tuple[np.ndarray, int]:
    """Synthesize one line. Returns loudness-normalised float32 mono and its sample rate."""
    v = get(voice_id)
    if lang not in v["languages"]:
        raise ValueError(f"{v['name']} cannot speak {lang.upper()}. Choose a {lang.upper()} voice for this character.")
    rate, gain = DELIVERY.get(emotion, (1.0, 0)); rate *= speed
    if v["engine"] == "sarvam":
        x, sr = sarvam_tts(text, voice_id.split(":")[1], lang, key, rate, {"neutral": .55}.get(emotion, .75), client)
    elif v["engine"] == "kokoro":
        x, sr = Kokoro.load()(text, voice_id.split(":")[1], lang, rate)
    else:
        x, sr, _ = espeak.synth(text, LANG[lang], int(165 * rate), 50, voice_id.split(":")[1])
    from .align import trim
    a, b = trim(x, sr); x = x[a:b]
    active = np.abs(x) > .02
    rms = float(np.sqrt((x[active] ** 2).mean())) if active.any() else .05
    x = x * (.11 / max(rms, 1e-4)) * 10 ** (gain / 20)
    f = int(sr * .008); x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f)
    peak = np.abs(x).max()
    return (np.tanh(x * .9) / .9 if peak > .95 else x).astype(np.float32), sr
