"""eSpeak NG through ctypes: phonemes (IPA) with exact timings, plus a formant fallback voice.

The timed phonemes drive lip-sync for *any* voice: see align.py.
"""
from __future__ import annotations

import ctypes as ct
import threading

import numpy as np

_lib = None
_lock = threading.RLock()
RATE = 22050


class _Id(ct.Union):
    _fields_ = [("number", ct.c_int), ("name", ct.c_char_p), ("string", ct.c_char * 8)]


class _Event(ct.Structure):
    _fields_ = [("type", ct.c_int), ("unique", ct.c_uint), ("text_position", ct.c_int), ("length", ct.c_int),
                ("audio_position", ct.c_int), ("sample", ct.c_int), ("user_data", ct.c_void_p), ("id", _Id)]


_CB = ct.CFUNCTYPE(ct.c_int, ct.POINTER(ct.c_short), ct.c_int, ct.POINTER(_Event))
_state: dict = {}


def _callback(wav, n, events):
    if wav and n > 0:
        _state["pcm"].append(np.ctypeslib.as_array(wav, (n,)).copy())
    i = 0
    while events[i].type != 0:
        e = events[i]
        if e.type == 7:
            _state["ph"].append((e.audio_position / 1000, bytes(e.id.string).split(b"\0")[0].decode("utf-8", "ignore")))
        i += 1
    return 0


_cb = _CB(_callback)


def _load():
    global _lib
    if _lib is None:
        import espeakng_loader
        lib = ct.CDLL(espeakng_loader.get_library_path())
        global RATE
        RATE = lib.espeak_Initialize(1, 0, espeakng_loader.get_data_path().encode(), 0x0003 | 0x8000)
        if RATE <= 0:
            raise RuntimeError("eSpeak NG failed to initialise")
        lib.espeak_TextToPhonemes.restype = ct.c_char_p
        lib.espeak_SetSynthCallback(_cb)
        _lib = lib
    return _lib


def synth(text: str, voice: str = "en-us", rate=165, pitch=50, variant="") -> tuple[np.ndarray, int, list]:
    """Returns (float32 mono, sample rate, [(seconds, ipa), ...])."""
    with _lock:
        lib = _load(); _state.update(pcm=[], ph=[])
        name = (voice + (f"+{variant}" if variant else "")).encode()
        if lib.espeak_SetVoiceByName(name) != 0:
            raise ValueError(f"eSpeak has no voice for {voice!r}")
        lib.espeak_SetParameter(1, int(rate), 0); lib.espeak_SetParameter(3, int(pitch), 0)
        b = text.encode("utf-8")
        if lib.espeak_Synth(b, len(b) + 1, 0, 1, 0, 1, None, None) != 0:
            raise RuntimeError("eSpeak synthesis failed")
        lib.espeak_Synchronize()
        pcm = np.concatenate(_state["pcm"]) if _state["pcm"] else np.zeros(RATE // 4, np.int16)
        return pcm.astype(np.float32) / 32768, RATE, list(_state["ph"])


def ipa(text: str, voice: str) -> str:
    """Phonemise, keeping punctuation because neural voices use it for phrasing."""
    import re
    with _lock:
        lib = _load(); lib.espeak_SetVoiceByName(voice.encode()); out = []
        for part in re.split(r"([;:,.!?¡¿—…\"“”()।॥])", text):
            if not part.strip():
                continue
            if re.fullmatch(r"[;:,.!?¡¿—…\"“”()।॥]", part):
                out.append({"।": ".", "॥": "."}.get(part, part)); continue
            ptr = ct.c_char_p(part.strip().encode("utf-8")); ref = ct.c_void_p(ct.cast(ptr, ct.c_void_p).value); words = []
            while ref.value:
                r = lib.espeak_TextToPhonemes(ct.byref(ref), 1, 0x02)
                if r:
                    words.append(r.decode("utf-8").strip())
            out.append((" " if out else "") + re.sub(r"\([a-z\-]+\)", "", " ".join(words)))
        return "".join(out).strip()
