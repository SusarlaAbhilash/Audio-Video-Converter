"""Subtitle timing, translation and formats."""
from __future__ import annotations

import re

LANGUAGES = {"en": ("English", "en-IN", "eng"), "as": ("Assamese", "as-IN", "asm"), "bn": ("Bengali", "bn-IN", "ben"), "brx": ("Bodo", "brx-IN", "brx"), "doi": ("Dogri", "doi-IN", "doi"), "gu": ("Gujarati", "gu-IN", "guj"), "hi": ("Hindi", "hi-IN", "hin"),
             "kn": ("Kannada", "kn-IN", "kan"), "ks": ("Kashmiri", "ks-IN", "kas"), "kok": ("Konkani", "kok-IN", "kok"), "mai": ("Maithili", "mai-IN", "mai"), "ml": ("Malayalam", "ml-IN", "mal"), "mni": ("Manipuri (Meiteilon)", "mni-IN", "mni"), "mr": ("Marathi", "mr-IN", "mar"),
             "ne": ("Nepali", "ne-IN", "nep"), "od": ("Odia", "od-IN", "ori"), "pa": ("Punjabi", "pa-IN", "pan"), "sa": ("Sanskrit", "sa-IN", "san"), "sat": ("Santali", "sat-IN", "sat"), "sd": ("Sindhi", "sd-IN", "snd"), "ta": ("Tamil", "ta-IN", "tam"), "te": ("Telugu", "te-IN", "tel"), "ur": ("Urdu", "ur-IN", "urd")}


def wrap(text: str, width=40) -> list[str]:
    """Pack words into balanced two-line captions; returns one string per caption."""
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    out = []
    for i in range(0, len(lines), 2):
        words = " ".join(lines[i:i + 2]).split()
        if len(lines[i:i + 2]) == 2:
            best = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
            out.append(" ".join(words[:best]) + "\n" + " ".join(words[best:]))
        else:
            out.append(" ".join(words))
    return out


def cues(lines: list[dict], texts: dict[str, str], total: float) -> list[tuple[float, float, str]]:
    """lines: [{id, start, end, speaker}] on the movie clock; texts: line id -> subtitle text."""
    out = []
    for l in lines:
        body = re.sub(r"\s+", " ", texts.get(l["id"], "")).strip()
        if not body:
            continue
        parts = wrap(body); span = max(.3, l["end"] - l["start"]); size = sum(len(p) for p in parts); t = l["start"]
        for p in parts:
            d = span * len(p) / size; out.append([t, t + d, ("(V.O.) " if False else "") + p]); t += d
    for i, c in enumerate(out):                             # hold for reading, never overlap the next caption
        limit = out[i + 1][0] - .04 if i + 1 < len(out) else total
        c[1] = round(min(limit, max(c[1] + .25, c[0] + max(.9, len(c[2]) / 20))), 3); c[0] = round(c[0], 3)
    return [tuple(c) for c in out if c[1] - c[0] > .15]


def stamp(t, sep=","):
    ms = int(round(t * 1000)); return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def srt(c) -> str:
    return "\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n" for i, (a, b, t) in enumerate(c, 1))


def vtt(c) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{stamp(a, '.')} --> {stamp(b, '.')}\n{t}\n" for a, b, t in c)


def translate(texts: list[str], sources: list[str], target: str, key: str, cache_get, cache_put, client=None) -> list[str]:
    """Translate each line with Sarvam Translate; identical lines are never paid for twice."""
    import httpx
    from ..speech.voices import ProviderError
    out = []; c = client
    for text, src in zip(texts, sources):
        if src == target or not text.strip():
            out.append(text); continue
        hit = cache_get(text, src, target)
        if hit is not None:
            out.append(hit); continue
        if not key:
            raise ProviderError(f"{LANGUAGES[target][0]} subtitles need your Sarvam API key, or type the translations in the Subtitles tab.")
        c = c or httpx.Client(timeout=60); done = []
        from ..speech.voices import split
        for part in split(text, 1900):
            r = c.post("https://api.sarvam.ai/translate", headers={"api-subscription-key": key}, json={"input": part, "source_language_code": LANGUAGES.get(src, LANGUAGES["en"])[1], "target_language_code": LANGUAGES[target][1], "model": "sarvam-translate:v1", "mode": "formal"})
            if r.status_code != 200:
                raise ProviderError({401: "Sarvam rejected the API key.", 402: "Your Sarvam account is out of credits.", 403: "Sarvam rejected the API key.", 429: "Sarvam is rate-limiting translation."}.get(r.status_code, f"Sarvam translation to {LANGUAGES[target][0]} failed (HTTP {r.status_code})."), r.status_code == 429 or r.status_code >= 500)
            done.append(r.json()["translated_text"])
        res = " ".join(done); cache_put(text, src, target, res); out.append(res)
    return out
