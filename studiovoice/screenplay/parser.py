"""Screenplay parser: plain text, Fountain, Final Draft (.fdx), Word, English and Indian scripts.

Contract: nothing is silently dropped. Every input line ends up in an element, and anything the
parser had to guess about is reported as a warning with its line number.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile

HEADING = re.compile(r"^\s*(?:(?:scene|sc)\.?\s*)?(?:[0-9]+[A-Za-z]?[.)]?\s+)?((?:INT\.?\s*/\s*EXT|EXT\.?\s*/\s*INT|INT|EXT|EST|I/E)[.\s:\-–].+)$", re.I)
HEADING_IN = re.compile(r"^\s*(?:[0-9]+[A-Za-z]?[.)]?\s+)?((?:లోపల|బయట|అంతర్గతం|బాహ్యం|अंदर|बाहर|आंतरिक|बाहरी)[\s.:\-–].+)$")
NUMBERED = re.compile(r"^\s*(?:scene|సీన్|దృశ్యం|दृश्य)\s*[-#:]?\s*([0-9]+)\s*[:.\-–]?\s*(.*)$", re.I)
TRANSITION = re.compile(r"^(?:FADE (?:IN|OUT|TO).*|(?:SMASH |MATCH |JUMP |HARD )?CUT TO.*|DISSOLVE TO.*|WIPE TO.*|IRIS (?:IN|OUT).*|CUT TO BLACK.*|INTERCUT.*|THE END\.?|END\.?|END OF .*)$", re.I)
EXTENSION = re.compile(r"\s*\((V\.?\s?O\.?|O\.?\s?S\.?|O\.?\s?C\.?|CONT['’]?D\.?|CONTINUED|PRE-?LAP|ON PHONE|INTO PHONE|FILTERED)\)\s*", re.I)
INLINE = re.compile(r"^([^\s:.!?,;()][^:.!?,;()]{0,38}?)\s*(\([^)]*\))?\s*:\s*(\S.*)$")
LABELS = {"title", "author", "authors", "credit", "source", "draft date", "contact", "note", "copyright", "revision", "date", "time", "location", "genre", "logline", "synopsis", "characters", "cast"}
NOT_CUE = {"CONTINUED", "MORE", "LATER", "MOMENTS LATER", "THE END", "END", "MONTAGE", "FLASHBACK", "END FLASHBACK", "BACK TO SCENE", "TITLE CARD", "SUPER", "INTERVAL", "SERIES OF SHOTS", "BLACK", "SILENCE", "ACT ONE", "ACT TWO", "ACT THREE", "BANG", "CRASH", "BOOM"}


def _latin(s):
    return any("LATIN" in unicodedata.name(c, "") for c in s if c.isalpha())


def clean_name(s: str) -> tuple[str, str | None]:
    s = s.strip().lstrip("@").rstrip("^").strip()
    ext = EXTENSION.findall(s)
    s = re.sub(r"\s+", " ", EXTENSION.sub(" ", s)).strip(" :-")
    label = None
    for e in ext:
        k = re.sub(r"[^A-Z]", "", e.upper())
        if k in ("VO", "PRELAP"):
            label = "V.O."
        elif k in ("OS", "OC"):
            label = "O.S."
        elif "PHONE" in k or k == "FILTERED":
            label = "PHONE"
    return (s.upper() if _latin(s) else s), label


def _cue(line, prev_blank, nxt, known):
    raw = line.strip()
    if raw.startswith("@") and len(raw) > 1:
        return True
    if not raw or len(raw) > 60 or not nxt.strip():
        return False
    name, _ = clean_name(re.sub(r"\([^)]*\)", lambda m: m.group(0) if EXTENSION.fullmatch(m.group(0)) else "", raw))
    if not name or len(name.split()) > 5 or name in NOT_CUE or TRANSITION.match(raw):
        return False
    if re.search(r"[.!?,;।]$", name) and not re.search(r"\b(MR|MRS|DR|MS|SR|JR)\.$", name):
        return False
    if name in known:
        return True
    if _latin(name):
        return prev_blank and raw == raw.upper() and bool(re.search(r"[A-Z]", raw))
    letters = [c for c in name if c.isalpha()]              # scripts without capitals: rely on layout
    return prev_blank and bool(letters) and len(name.split()) <= 3


def parse(text: str) -> dict:
    if not isinstance(text, str):
        raise TypeError("script must be text")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").replace("\ufeff", "").split("\n")
    lines = [re.sub(r"\[\[.*?\]\]", "", l) for l in lines]
    elements, warnings, speakers, title = [], [], {}, {}
    i = 0
    if lines and re.match(r"^(title|credit|author)s?\s*:", lines[0], re.I):   # Fountain title page
        while i < len(lines) and lines[i].strip():
            m = re.match(r"^([A-Za-z ]+):\s*(.*)$", lines[i])
            if m:
                key = m.group(1).strip().lower(); title[key] = m.group(2).strip()
            elif title:
                title[key] = (title[key] + " " + lines[i].strip()).strip()
            i += 1

    def add(kind, body, line, **k):
        elements.append({"kind": kind, "text": body, "line": line + 1, **k})

    def speaker(name, line):
        if name not in speakers:
            speakers[name] = {"name": name, "lines": 0, "words": 0, "first_line": line + 1}
        return speakers[name]
    known: set[str] = set()
    boneyard = False
    prev_blank = True
    ambiguous = []
    while i < len(lines):
        s = lines[i].strip()
        if boneyard or s.startswith("/*"):
            boneyard = "*/" not in s; i += 1; continue
        if not s or re.fullmatch(r"[=\-_*~]{3,}", s) or re.fullmatch(r"\(?(MORE|CONTINUED)\)?:?", s, re.I) or re.fullmatch(r"\d{1,3}\.?", s):
            prev_blank = True; i += 1; continue
        if s.startswith("#") or (s.startswith("=") and not s.startswith("==")):
            add("section", s.lstrip("#= "), i); prev_blank = True; i += 1; continue
        forced = s.startswith(".") and not s.startswith("..") and len(s) > 1
        h = HEADING.match(s) or HEADING_IN.match(s)
        if h or forced:
            add("heading", (s[1:] if forced else h.group(1)).strip(), i); prev_blank = True; i += 1; continue
        n = NUMBERED.match(s)
        if n and prev_blank:
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if not n.group(2) and j < len(lines) and (HEADING.match(lines[j]) or HEADING_IN.match(lines[j])):
                i = j; continue
            add("heading", n.group(2) or f"SCENE {n.group(1)}", i); prev_blank = True; i += 1; continue
        if (s.startswith(">") and not s.endswith("<")) or TRANSITION.match(s):
            add("transition", s.lstrip("> "), i); prev_blank = True; i += 1; continue
        m = INLINE.match(s)
        if m and m.group(1).strip().lower() not in LABELS:
            name, ext = clean_name(m.group(1) + (" " + m.group(2) if m.group(2) and EXTENSION.fullmatch(m.group(2)) else ""))
            words = name.split()
            ok = len(words) <= 4 and (name in known or m.group(1).strip() == m.group(1).strip().upper() or not _latin(name) or all(w[:1].isupper() for w in m.group(1).split()))
            if ok:
                delivery = m.group(2)[1:-1].strip() if m.group(2) and not EXTENSION.fullmatch(m.group(2)) else None
                body = m.group(3).strip()
                p = re.match(r"^\(([^)]*)\)\s*(.+)$", body)
                if p:
                    delivery, body = p.group(1).strip(), p.group(2)
                sp = speaker(name, i); sp["lines"] += 1; sp["words"] += len(body.split()); known.add(name)
                add("dialogue", body, i, speaker=name, delivery=delivery, extension=ext); prev_blank = True; i += 1; continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if not s.startswith("!") and _cue(s, prev_blank, nxt, known):
            first = clean_name(re.sub(r"\((?!V|O|C|PRE|ON|INTO|FILT)[^)]*\)", "", s))
            name, ext = first; start = i; i += 1
            delivery, chunk, got = None, [], False
            while i < len(lines) and lines[i].strip():
                t = lines[i].strip()
                if HEADING.match(t) or HEADING_IN.match(t):
                    break
                p = re.fullmatch(r"\((.*)\)", t)
                if p:
                    if chunk:
                        body = " ".join(chunk); add("dialogue", body, start, speaker=name, delivery=delivery, extension=ext); speaker(name, start)["lines"] += 1; speakers[name]["words"] += len(body.split()); chunk = []; got = True
                    delivery = p.group(1).strip()
                else:
                    chunk.append(t)
                i += 1
            if chunk:
                body = " ".join(chunk); add("dialogue", body, start, speaker=name, delivery=delivery, extension=ext); speaker(name, start)["lines"] += 1; speakers[name]["words"] += len(body.split()); got = True
            if not got:
                add("action", s, start); warnings.append({"line": start + 1, "message": f"“{s}” looks like a character name but has no dialogue; kept as action."})
            else:
                known.add(name)
                if not _latin(name):
                    ambiguous.append((start, name))
            prev_blank = True; continue
        body = [s.lstrip("!")]; start = i; i += 1
        while i < len(lines) and lines[i].strip() and not HEADING.match(lines[i]) and not HEADING_IN.match(lines[i]) and not INLINE.match(lines[i].strip()) and not TRANSITION.match(lines[i].strip()):
            body.append(lines[i].strip()); i += 1
        add("action", re.sub(r"[*_]{1,3}(\S.*?\S|\S)[*_]{1,3}", r"\1", " ".join(body)), start); prev_blank = i < len(lines) and not lines[i].strip()
    for ln, name in ambiguous:                              # layout-only cues deserve a second look
        if speakers[name]["lines"] == 1:
            warnings.append({"line": ln + 1, "message": f"“{name}” was read as a speaker because of its position. If it is action, start the line with “!”."})
    if not any(e["kind"] == "heading" for e in elements) and elements:
        warnings.append({"line": 1, "message": "No scene headings found, so everything is one scene. Add lines such as “INT. HOUSE - DAY”."})
    if not elements:
        warnings.append({"line": 1, "message": "The screenplay is empty."})
    for e in elements:                                      # people introduced as "RAVI (62)" who never speak
        if e["kind"] == "action":
            for m in re.finditer(r"(?<![\w])([A-Z][A-Z .'\-]{1,24}?)\s*\((?:age[d]?\s*)?\d{1,2}(?:s|\s*years?)?\)", e["text"]):
                name = m.group(1).strip()
                if name not in speakers and name not in NOT_CUE:
                    speakers[name] = {"name": name, "lines": 0, "words": 0, "first_line": e["line"]}
    near = sorted(speakers)
    for a in near:                                          # RAVI / RAVl style typos split a character in two
        for b in near:
            if a < b and len(a) > 3 and abs(len(a) - len(b)) <= 1 and sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b)) == 1:
                warnings.append({"line": speakers[b]["first_line"], "message": f"“{a}” and “{b}” differ by one letter. Are they the same person?"})
    return {"elements": elements, "speakers": list(speakers.values()), "warnings": warnings, "title": title,
            "counts": {k: sum(e["kind"] == k for e in elements) for k in ("heading", "action", "dialogue", "transition")}}


def language_of(text: str) -> str:
    """Dominant script of a line, as an ISO code used for voice selection."""
    ranges = {"te": (0x0C00, 0x0C7F), "hi": (0x0900, 0x097F), "ta": (0x0B80, 0x0BFF), "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F),
              "bn": (0x0980, 0x09FF), "gu": (0x0A80, 0x0AFF), "pa": (0x0A00, 0x0A7F), "od": (0x0B00, 0x0B7F), "ur": (0x0600, 0x06FF)}
    count = {k: sum(a <= ord(c) <= b for c in text) for k, (a, b) in ranges.items()}
    best = max(count, key=count.get)
    return best if count[best] > .3 * max(1, sum(c.isalpha() for c in text)) else "en"


def read_file(name: str, data: bytes) -> str:
    ext = name.lower().rsplit(".", 1)[-1]
    if ext in ("txt", "md", "fountain", "spmd"):
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                return data.decode(enc)
            except UnicodeError:
                continue
        raise ValueError("The file is not readable text.")
    if ext == "docx":
        from docx import Document
        try:
            doc = Document(io.BytesIO(data))
        except (zipfile.BadZipFile, KeyError, ValueError) as e:
            raise ValueError("That Word file could not be opened.") from e
        out = []
        for p in doc.paragraphs:
            t = p.text.strip("\n"); style = (p.style.name or "").lower() if p.style else ""
            if "character" in style and out and out[-1]:
                out.append("")
            out.append(t)
            if t and not any(k in style for k in ("character", "parenthetical")) and ("dialogue" in style or "action" in style or "heading" in style):
                out.append("")
        return "\n".join(out)
    if ext == "fdx":
        from defusedxml import ElementTree
        try:
            root = ElementTree.fromstring(data)
        except Exception as e:
            raise ValueError("That Final Draft file could not be read.") from e
        out = []
        for p in root.iterfind("./Content/Paragraph"):
            t = "".join(x.text or "" for x in p.iter("Text")).strip(); k = p.get("Type", "Action")
            if not t:
                continue
            if k == "Scene Heading":
                out += ["", t if HEADING.match(t) else "." + t, ""]
            elif k == "Character":
                out += ["", "@" + t]
            elif k == "Parenthetical":
                out.append(t if t.startswith("(") else f"({t})")
            elif k == "Dialogue":
                out.append(t)
            elif k == "Transition":
                out += ["", "> " + t, ""]
            else:
                out += ["", "!" + t if t == t.upper() else t, ""]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    if ext == "pdf":
        from pypdf import PdfReader
        try:
            pages = [p.extract_text(extraction_mode="layout") for p in PdfReader(io.BytesIO(data)).pages]
        except Exception as e:
            raise ValueError("That PDF could not be read.") from e
        text = re.sub(r"[ \t]+\n", "\n", "\n".join(pages))
        if len(text.strip()) < 20:
            raise ValueError("This PDF contains scanned pages, not text. Export the script as text, Word or Fountain.")
        return "\n".join(l.strip() for l in text.split("\n"))
    raise ValueError("Use a .txt, .md, .fountain, .fdx, .docx or .pdf screenplay.")
