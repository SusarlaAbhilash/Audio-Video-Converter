"""Breaks a parsed screenplay into scenes, blocking and shots with conventional film coverage."""
from __future__ import annotations

import hashlib
import re

from . import catalog as C
from .parser import language_of, parse

WPS = {"en": 2.55, "te": 1.75, "hi": 2.3}


class TooLong(ValueError):
    pass


def sid(*p) -> str:
    return hashlib.sha1("\x1f".join(map(str, p)).encode()).hexdigest()[:12]


def speech_seconds(text: str) -> float:
    lang = language_of(text)
    return round(max(.7, len(text.split()) / WPS.get(lang, 1.9)) + .18 * len(re.findall(r"[,;:]", text)) + .32 * len(re.findall(r"[.!?।]", text)), 2)


def sentences(text: str, limit=24) -> list[str]:
    parts = [p for p in re.split(r"(?<=[.!?।…])\s+", text.strip()) if p]
    out: list[str] = []
    for p in parts:
        words = p.split()
        if out and len(out[-1].split()) + len(words) <= limit:
            out[-1] += " " + p
            continue
        while len(words) > limit * 1.4:                     # long unpunctuated speech: cut at a comma when possible
            cut = next((k for k in range(limit, limit // 2, -1) if words[k - 1].endswith((",", ";"))), limit)
            out.append(" ".join(words[:cut])); words = words[cut:]
        if words:
            out.append(" ".join(words))
    return out or [text]


def classify_heading(h: str) -> dict:
    up = h.upper()
    interior = None
    if re.match(r"\s*(?:\d+\w?[.)]?\s*)?(INT|I/E)", up) or re.match(r"\s*(లోపల|अंदर)", h):
        interior = True
    elif re.match(r"\s*(?:\d+\w?[.)]?\s*)?(EXT)", up) or re.match(r"\s*(బయట|बाहर)", h):
        interior = False
    body = re.sub(r"^\s*(?:\d+\w?[.)]?\s*)?(INT\.?\s*/\s*EXT|EXT\.?\s*/\s*INT|INT|EXT|I/E|EST)[.\s:\-–]*", "", h, flags=re.I)
    parts = re.split(r"\s+[-–—]+\s+|\s*[–—]\s*", body)
    place = parts[0].strip(" .-") or h
    time = C.match(" ".join(parts[1:]) or body, C.TIMES, 1) or C.match(body, C.TIMES, 1)
    pool = {k: v for k, v in C.LOCATIONS.items() if interior is None or v[1] == interior}
    loc = C.match(place, pool, 3) or C.match(body, pool, 3)
    guessed = loc is None
    loc = loc or ("living_room" if interior in (True, None) else "street")
    return {"place": place, "time": time or "DAY", "location": loc, "location_guessed": guessed, "interior": C.LOCATIONS[loc][1], "time_given": time is not None}


def emotion_of(delivery: str | None, text: str, context="") -> str:
    e = C.match(delivery or "", C.EMOTIONS, 1)
    if not e and text:
        e = C.match(text, {k: v for k, v in C.EMOTIONS.items() if k in ("cry", "angry", "fear")}, 1) if len(text) < 60 else None
        if not e and text.count("!") >= 2:
            e = "angry"
    return e or C.match(context, C.EMOTIONS, 1) or "neutral"


def mood_of(scene_text: str, emotions: list[str], location: str) -> str:
    if location == "temple":
        return "devotional"
    score = {k: emotions.count(k) for k in set(emotions)}
    sad = score.get("sad", 0) + score.get("cry", 0); ang = score.get("angry", 0) + score.get("fear", 0); joy = score.get("happy", 0) + score.get("laugh", 0)
    low = scene_text.lower()
    if re.search(r"\b(chase|fight|explosion|gun|attack|escape)\b", low):
        return "action"
    if re.search(r"\b(secret|mystery|shadow|whisper|hidden|clue)\b", low):
        return "mystery"
    if re.search(r"\b(love|kiss|romance|heart)\b|ప్రేమ", low) and ang == 0:
        return "romantic"
    best = max((sad, "sad"), (ang, "tense"), (joy, "happy"))
    return best[1] if best[0] else "neutral"


def mentioned(text: str, names: list[str]) -> list[str]:
    hits = []
    for n in names:
        m = re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text, re.I) if n.isascii() else (re.search(re.escape(n), text))
        if m:
            hits.append((m.start(), n))
    return [n for _, n in sorted(hits)]


TOGETHER = re.compile(r"\b(they|them|both|together|everyone|all of them)\b|వారు|వాళ్ళు|వాళ్లు|ఇద్దరూ|అందరూ|वे दोनों|सब", re.I)
SOMEONE = re.compile(r"\b(he|she|his|her|him|hers|man|woman|boy|girl)\b|అతను|అతడు|ఆమె|वह", re.I)


def plan(script: str, parsed: dict | None = None, pace="normal", narrate=False, max_shots=1500) -> dict:
    parsed = parsed or parse(script)
    names = [s["name"] for s in parsed["speakers"]]
    onscreen = {e["speaker"] for e in parsed["elements"] if e["kind"] == "dialogue" and e.get("extension") != "V.O."}
    onscreen |= {s["name"] for s in parsed["speakers"] if any(mentioned(e["text"], [s["name"]]) for e in parsed["elements"] if e["kind"] == "action")}
    k_pace = {"slow": 1.25, "normal": 1.0, "fast": .8}[pace]
    scenes, cur, used = [], None, {}
    for e in parsed["elements"]:
        if e["kind"] == "heading":
            cur = {"heading": e["text"], "line": e["line"], "items": []}; scenes.append(cur)
        elif e["kind"] == "section":
            continue
        else:
            if cur is None:
                cur = {"heading": "UNTITLED SCENE", "line": 1, "items": []}; scenes.append(cur)
            cur["items"].append(e)
    warnings, out, total = [], [], 0
    prev_loc = None
    for n, sc in enumerate(scenes, 1):
        info = classify_heading(sc["heading"])
        if info["location_guessed"] and sc["heading"] != "UNTITLED SCENE":
            warnings.append({"line": sc["line"], "message": f"Scene {n}: no matching set for “{info['place']}”; using {C.LOCATIONS[info['location']][0]}. Change it on the storyboard."})
        text = " ".join(i["text"] for i in sc["items"])
        action = " ".join(i["text"] for i in sc["items"] if i["kind"] == "action")
        weather = C.match(sc["heading"] + " " + action, {k: v for k, v in C.WEATHER.items() if k}, 1) or ""
        if info["interior"] and weather in ("rain", "snow"):
            weather = ""
        cast = []
        for i in sc["items"]:
            who = [i["speaker"]] if i["kind"] == "dialogue" and i.get("extension") not in ("V.O.",) else mentioned(i["text"], [x for x in names if x in onscreen]) if i["kind"] == "action" else []
            for w in who:
                if w not in cast:
                    cast.append(w)
        base = sid("scene", n if not sc["items"] else "", sc["heading"], used.setdefault(sc["heading"], 0)); used[sc["heading"]] += 1
        shots: list[dict] = []
        seen: dict[str, int] = {}

        def shot(key, **f):
            seen[key] = seen.get(key, 0) + 1
            s = {"id": base + "-" + sid(key, seen[key]), "size": "medium", "move": "static", "height": "eye", "subject": cast[0] if cast else None, "over": None, "cast": cast[:6],
                 "action": "", "dialogue": [], "acts": {}, "seconds": 3.0, "transition": "cut", "note": "", **f}
            shots.append(s); return s
        items = sc["items"]
        scenery = [q.strip() for q in re.split(r"(?<=[.!?।])\s+", action) if q.strip() and not mentioned(q, names) and (not C.match(q, C.CLIPS, 1) or re.match(r"(an?|the|behind|beyond|near|in|on|at|around)\b", q.strip(), re.I)) and not re.match(r"(they|both|he|she|his|her)\b|వారు|వాళ్ళు|ఇద్దరూ|ఆమె|అతను", q.strip(), re.I)]
        ctx_emotion, last_speaker, streak, intensity = "neutral", None, 0, 0
        opening = next((i["text"] for i in items if i["kind"] == "action"), "")
        new_place = info["place"] != prev_loc; prev_loc = info["place"]
        lead_action = bool(items) and items[0]["kind"] == "action"
        if new_place and not info["interior"]:
            # People already in the scene must be visible in the opening view; arrivals must not be.
            here = [] if re.search(r"\b(enters?|arrives?|appears?|walks in|comes in|runs in)\b|వస్తా|వస్తుం|ప్రవేశి", opening, re.I) else [c for c in cast if c in mentioned(opening, cast)]
            shot("establish", size="establishing", move="crane_down", cast=here, subject=None, action=sc["heading"], seconds=round(3.2 * k_pace, 1),
                 acts={c: {"clip": C.match(opening, C.CLIPS, 1) or "idle_wait", "emotion": "neutral"} for c in here})
        elif not lead_action and cast:
            shot("master", size="wide", move="push_in", action=opening or sc["heading"], seconds=round(2.6 * k_pace, 1), acts={c: {"clip": "idle" if q % 2 == 0 else "idle_wait", "emotion": "neutral"} for q, c in enumerate(cast)})
        total_lines = sum(i["kind"] == "dialogue" for i in items); line_no = 0; first_wide = any(s["size"] == "wide" for s in shots)
        for i in items:
            if i["kind"] == "transition":
                if shots:
                    t = i["text"].upper(); shots[-1]["transition_out"] = "fade_out" if "FADE" in t and "IN" not in t else "dissolve" if "DISSOLVE" in t else "black" if "BLACK" in t else "cut"
                continue
            if i["kind"] == "action":
                for part in sentences(i["text"], 30):
                    clip = C.match(part, C.CLIPS, 1); emo = C.match(part, C.EMOTIONS, 1); named = mentioned(part, cast); met = [c for c in cast if any(c in s["cast"] for s in shots)]
                    view = not named and not clip and not emo and not TOGETHER.search(part) and not SOMEONE.search(part)       # the place itself, not a person
                    who = named or (met or cast)[:4] if TOGETHER.search(part) or view else named or ([last_speaker] if last_speaker in cast else (met or cast)[:1]); clip = clip or "idle"
                    ctx_emotion = emo or ctx_emotion
                    moving = clip.startswith(("walk", "run"))
                    size = "wide" if (not first_wide or len(who) > 2) else "full" if moving else "medium_full" if clip in ("sit", "sit_think", "sit_grief", "pick_up", "handshake") else "medium"
                    if re.search(r"\b(close on|close up|insert|eyes|face|tear)\b", part, re.I):
                        size = "close_up"
                    pair = not named and len(who) > 1; size = "wide" if view and size != "close_up" else "full" if pair and size == "medium" else size
                    first_wide = True
                    acts = {c: {"clip": clip if c in who[:1] or (moving and c in who) else ("idle" if q % 2 else "idle_wait"), "emotion": ctx_emotion if c in who else "neutral"} for q, c in enumerate(cast)}
                    d = max(2.4, min(8.0, len(part.split()) * .30 + 1.5)) * k_pace
                    s = shot("a:" + part, size=size, subject=None if view or pair else who[0] if who else None, action=part, seconds=round(d, 1), acts=acts,
                             cast=who[:4] if size != "wide" and who else cast[:6], move="handheld" if clip == "run" else "track_right" if moving else "push_in" if size in ("wide", "close_up") else "static")
                    if narrate:
                        s["dialogue"].append({"id": sid(s["id"], "n"), "speaker": "NARRATOR", "text": part, "delivery": None, "extension": "V.O.", "emotion": "neutral", "language": language_of(part)})
                        s["seconds"] = round(max(d, speech_seconds(part) + .8), 1)
                continue
            line_no += 1
            who, vo = i["speaker"], i.get("extension") == "V.O." or i["speaker"] not in onscreen
            emo = emotion_of(i.get("delivery"), i["text"], "") if i.get("delivery") else emotion_of(None, i["text"], ctx_emotion if ctx_emotion in ("sad", "angry", "fear", "cry") else "")
            intensity = max(0, intensity - 1) + (2 if emo in ("angry", "cry", "fear") else 1 if emo != "neutral" else 0)
            streak = streak + 1 if who == last_speaker else 0
            others = [c for c in cast if c != who]
            chunks = sentences(i["text"])
            short = len(i["text"].split()) <= 4 and shots and shots[-1]["dialogue"] and len(shots[-1]["dialogue"]) < 2 and shots[-1]["dialogue"][-1]["speaker"] != who and not vo and len(cast) == 2 and shots[-1]["size"] in ("medium", "medium_full") and not shots[-1]["over"]
            for q, part in enumerate(chunks):
                d = {"id": sid(base, who, part, line_no, q), "speaker": who, "text": part, "delivery": i.get("delivery"), "extension": i.get("extension"), "emotion": emo, "language": language_of(part)}
                if short:
                    shots[-1]["dialogue"].append(d); shots[-1]["acts"].setdefault(who, {})["emotion"] = emo; shots[-1]["acts"][who]["clip"] = "talk_b"
                    shots[-1]["seconds"] = round(shots[-1]["seconds"] + speech_seconds(part) + .35, 1); continue
                talk = {"angry": ("argue_a", "argue_c"), "cry": ("sad", "sad"), "laugh": ("laugh", "laugh")}.get(emo, ("talk_a", "talk_b"))[(line_no + q) % 2]
                if i.get("extension") == "PHONE" or "phone" in (i.get("delivery") or "").lower():
                    talk = "phone"
                acts = {c: {"clip": talk if c == who else ("argue_b" if emo == "angry" and ctx_emotion == "angry" else "idle" if x % 2 else "idle_wait"),
                            "emotion": emo if c == who else ("neutral" if emo in ("happy", "laugh", "neutral") else "thoughtful")} for x, c in enumerate(cast)}
                ctx_emotion = emo if emo != "neutral" else ctx_emotion
                f = dict(subject=who if who in cast else (cast[0] if cast else None), dialogue=[d], acts=acts, seconds=round(speech_seconds(part) + .55, 1), action=i.get("delivery") or "")
                if vo:                                       # heard, not seen speaking: the body keeps doing what it was doing
                    prior = next((x["acts"] for x in reversed(shots) if x["acts"]), {})
                    f["acts"] = {c: {"clip": (prior.get(c) or {}).get("clip", "idle_wait"), "emotion": emo} for c in cast}
                    f.update(size="wide" if not cast else "medium", move="push_in", subject=cast[0] if cast else None)
                elif len(cast) == 1:
                    f.update(size=["medium", "medium_close", "close_up"][min(2, (line_no + q - 1) % 3 if intensity < 2 else 2)], move="push_in" if intensity >= 2 else "static")
                elif not first_wide:
                    f.update(size="medium_full" if len(cast) == 2 else "wide", move="static"); first_wide = True
                elif q and q % 2 and others:                 # cut to the listener under a long speech
                    f.update(size="medium_close", subject=others[0], move="static", note="reaction")
                elif intensity >= 3 or line_no == total_lines and total_lines > 2:
                    f.update(size="close_up", move="push_in")
                elif intensity >= 1 or streak:
                    f.update(size="medium_close")
                elif others and line_no % 5 == 0:
                    f.update(size="medium_full")
                else:
                    f.update(size="medium_close", over=others[(line_no - 1) % len(others)] if others else None)
                if f["size"] in ("medium_close", "close_up"):
                    f["cast"] = [f["subject"]] + ([f.get("over")] if f.get("over") else others[:1])
                    f["cast"] = [c for c in cast if c in f["cast"]]
                f["height"] = "low" if emo == "angry" and intensity >= 3 else "eye"
                first_wide = True; shot("d:" + who + ":" + part, **f)
            last_speaker = who if who in cast else last_speaker
        if not shots:
            shot("empty", size="establishing", cast=[], subject=None, action=sc["heading"], seconds=3.0, move="push_in")
        side = "left"
        for s in shots:                                     # one side of the line for the whole scene
            s["side"] = side
            taken: set[str] = set()                         # two people never play the same take in step
            for c in s["cast"]:
                a = s["acts"].get(c)
                if a and a["clip"] in taken and a["clip"] in ("idle", "idle_wait", "idle_shift", "talk_a", "talk_b", "argue_a", "argue_b", "argue_c"):
                    a["clip"] = next((x for x in (("argue_b", "argue_c", "argue_a") if a["clip"].startswith("argue") else ("idle_shift", "idle_wait", "idle", "look_around")) if x not in taken), a["clip"])
                if a:
                    taken.add(a["clip"])
        shots[0]["transition"] = "fade_in" if n == 1 else (out[-1]["shots"][-1].get("transition_out") or "cut") if out else "cut"
        if shots[0]["transition"] in ("fade_out", "black"):
            shots[0]["transition"] = "fade_in"
        total += len(shots)
        if total > max_shots:
            raise TooLong(f"This screenplay needs more than {max_shots} shots. Split it into parts or raise STUDIOVOICE_MAX_SHOTS.")
        emotions = [l["emotion"] for s in shots for l in s["dialogue"]] + [e2 for s in shots for e2 in [C.match(s["action"], C.EMOTIONS, 1)] if e2]
        out.append({"id": base, "index": n, "heading": sc["heading"], **{k: info[k] for k in ("place", "time", "location", "interior", "location_guessed")}, "weather": weather, "cast": cast, "scenery": " ".join(scenery)[:600],
                    "mood": mood_of(text, emotions, info["location"]), "shots": shots})
    for scn in out:
        for q, s in enumerate(scn["shots"], 1):
            s["index"] = q
    if out:
        out[-1]["shots"][-1]["transition_out"] = "fade_out"
    return {"scenes": out, "warnings": parsed["warnings"] + warnings, "scene_count": len(out), "shot_count": total,
            "seconds": round(sum(s["seconds"] for x in out for s in x["shots"]), 1), "title": parsed["title"], "speakers": parsed["speakers"]}


EDITABLE = {"size", "move", "height", "subject", "over", "cast", "acts", "seconds", "transition", "transition_out", "note", "lens", "side", "artwork", "prompt", "locked_seconds", "disabled", "speed", "take", "clip"}
SCENE_EDITABLE = {"location", "time", "weather", "mood", "interior", "artwork", "music", "set_seed"}


def merge(old: dict | None, new: dict) -> dict:
    """Re-plan after script edits while keeping the owner's manual changes to unchanged shots."""
    if not old:
        return new
    shots = {s["id"]: s for x in old.get("scenes", []) for s in x["shots"]}
    scenes = {x["id"]: x for x in old.get("scenes", [])}
    kept = 0; still = {s["id"] for x in new["scenes"] for s in x["shots"]}
    for x in new["scenes"]:
        for k in (scenes.get(x["id"]) or {}).get("edited", []):
            x[k] = scenes[x["id"]][k]; x.setdefault("edited", []).append(k)
        for i, s in enumerate(x["shots"]):
            o = shots.get(s["id"])
            if o and o.get("edited"):
                x["shots"][i] = {**s, **{k: o[k] for k in o["edited"] if k in o}, "edited": o["edited"]}; kept += 1
    new["kept_edits"] = kept; new["lost_clips"] = [s["clip"]["name"] for s in shots.values() if s.get("clip") and s["id"] not in still]
    return new


FEMALE = r"\b(she|her|hers|woman|girl|lady|mother|wife|daughter|sister|grandmother|grandma|aunt|queen|actress|mrs|ms|female)\b|ఆమె|అమ్మ|తల్లి|భార్య|కూతురు|చెల్లి|అక్క|మహిళ|యువతి|औरत|लड़की|माँ"
MALE = r"\b(he|his|him|man|boy|gentleman|father|husband|son|brother|grandfather|grandpa|uncle|king|mr|male)\b|అతను|అతడు|నాన్న|తండ్రి|భర్త|కొడుకు|తమ్ముడు|అన్న|యువకుడు|पुरुष|लड़का|पिता"
KIN = {"female": r"AMMA|MOTHER|MOM|GRANDMA|AMMAMMA|NANAMMA|AKKA|SISTER|WIFE|AUNT|GIRL|WOMAN|LADY|NURSE|అమ్మ|అక్క|చెల్లి", "male": r"NANNA|FATHER|DAD|GRANDPA|THATHA|ANNA|BROTHER|HUSBAND|UNCLE|BOY|MAN\b|నాన్న|తాత|అన్న|తమ్ముడు"}


def bible(script: str, parsed: dict, existing: list[dict] | None = None) -> list[dict]:
    """Create or extend character profiles from what the script actually says about each person."""
    have = {c["name"]: c for c in existing or []}
    action = [e["text"] for e in parsed["elements"] if e["kind"] == "action"]
    names = [s["name"] for s in parsed["speakers"]]
    out = list(existing or [])
    for idx, sp in enumerate(parsed["speakers"]):
        n = sp["name"]
        if n in have or n == "NARRATOR":
            continue
        intro = [s for t in action for s in re.split(r"(?<=[.!?।])\s+", t) if mentioned(s, [n])]
        own = []                                            # only the words that belong to this person
        for s in intro:
            marks = sorted((m.start(), x) for x in names for m in re.finditer(r"(?<!\w)" + re.escape(x) + r"(?!\w)", s, re.I))
            for q, (a0, x) in enumerate(marks):
                if x == n:
                    own.append(s[a0: marks[q + 1][0] if q + 1 < len(marks) else len(s)].strip(" ,;"))
        text = ". ".join(own[:4])
        g, sure = None, False
        for k, pat in KIN.items():
            if re.search(pat, n):
                g, sure = k, True
        near = re.search(re.escape(n) + r"\s*(?:\([^)]*\))?\s*,\s*([^,.;]+)", text, re.I)
        if not g and near:
            hits = {k for k, pat in (("female", FEMALE), ("male", MALE)) if re.search(pat, near.group(1), re.I)}
            if len(hits) == 1:
                g, sure = hits.pop(), True
        if not g:
            f, m = len(re.findall(FEMALE, text, re.I)), len(re.findall(MALE, text, re.I))
            if f != m:
                g, sure = ("female" if f > m else "male"), True
        if re.search(r"saree|sari|lehenga|చీర", text, re.I) and not sure:
            g, sure = "female", True
        a = re.search(re.escape(n) + r"[\s,(]*(?:age[d]?\s*)?(\d{1,2})\b", text, re.I) or re.search(r"\((?:age[d]?\s*)?(\d{1,2})s?\)", text) or re.search(r"\b(\d{1,2})[- ]years?[- ]old", text)
        age = int(a.group(1)) if a else 65 if re.search(r"\b(old|elderly|aged|grand\w+)\b|వృద్ధ|ముసలి|తాత", text + " " + n, re.I) else 12 if re.search(r"\b(child|kid|little)\b|పిల్ల", text, re.I) else 20 if re.search(r"\bteen", text, re.I) else 30
        g = g or "male"
        fem = g == "female"
        outfit = next((o for o, p in (("saree", r"saree|sari|చీర"), ("salwar", r"salwar|kurti|churidar|చుడీదార్"), ("suit", r"\bsuit\b|blazer"), ("uniform", r"uniform|constable|inspector|police|khaki|soldier"), ("kurta", r"kurta|కుర్తా"),
                                       ("lungi", r"lungi|panche|dhoti|పంచె|లుంగీ"), ("tshirt", r"t-?shirt|jeans|hoodie")) if re.search(p, text + " " + n, re.I)), "saree" if fem and age > 24 else "salwar" if fem else "kurta" if age > 55 else "shirt")
        pal = [(.10, .19, .34), (.36, .05, .07), (.05, .22, .17), (.42, .26, .06), (.24, .10, .28), (.30, .32, .34), (.05, .24, .28), (.40, .16, .06)]
        tint = lambda garments: next((C.COLORS[m.group(1).lower()] for m in re.finditer(r"\b(" + "|".join(c for c in C.COLORS if c.isascii()) + r")\b(?:[\s-]+\w+){0,2}?[\s-]+(?:" + garments + r")\b", text, re.I)), None)
        lower = tint(r"lungi|dhoti|panche|veshti|trousers|pants|jeans|skirt"); upper = tint(r"shirt|t-?shirt|kurta|kurti|saree|sari|salwar|suit|blouse|uniform|hoodie|jacket|dress")
        color = upper or next((C.COLORS[c] for c in C.COLORS if (re.search(rf"\b{c}\b", text, re.I) if c.isascii() else c in text)), None) or (C.COLORS["khaki"] if outfit == "uniform" else pal[idx % len(pal)])
        h = int(hashlib.sha1(n.encode()).hexdigest(), 16)
        hair = "bald" if re.search(r"\bbald\b", text, re.I) else "bun" if fem and (age > 50 or h % 4 == 0) else ["braid", "ponytail", "bun"][h % 3] if fem else ["side", "short", "curly", "short"][h % 4]
        fh = "none" if fem or age < 18 else "beard" if re.search(r"\bbeard|గడ్డం", text, re.I) else "moustache" if re.search(r"moustache|mustache|మీసం", text, re.I) or h % 3 == 0 or age > 50 else ["none", "stubble"][h % 2]
        out.append({"id": sid("char", n), "name": n, "gender": g, "gender_confirmed": sure, "age": age, "description": text[:600], "skin": ["wheatish", "tan", "brown", "wheatish"][h // 7 % 4], "hair": hair, "facial_hair": fh,
                    "outfit": outfit, "top_rgb": list(color), "bottom_rgb": list(lower) if lower else [.28, .20, .10] if outfit == "uniform" else [.60, .56, .48] if outfit in ("kurta", "salwar", "lungi") else [.05, .055, .07], "accent_rgb": [.50, .29, .06], "eyes": "brown",
                    "height": .5 + (h % 7 - 3) * .06, "weight": .45 + (h % 5) * .05, "muscle": .45 + (h % 3) * .08, "metadata": {}, "voices": {}, "references": [], "model": None, "history": []})
    return out
