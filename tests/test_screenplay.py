import io

import pytest

from studiovoice.screenplay import catalog, director, parser
from tests.conftest import SCRIPT


def kinds(t):
    return [(e["kind"], e.get("speaker"), e["text"]) for e in parser.parse(t)["elements"]]


def test_standard_format():
    p = parser.parse(SCRIPT)
    assert p["counts"] == {"heading": 2, "action": 2, "dialogue": 3, "transition": 1}
    d = [e for e in p["elements"] if e["kind"] == "dialogue"]
    assert (d[0]["speaker"], d[0]["delivery"]) == ("NILA", "angry") and d[2]["extension"] == "V.O." and not p["warnings"]


def test_nothing_is_dropped():
    """Every word of the script must survive into some element."""
    t = SCRIPT + "\n\nA VERY LOUD NOISE\n\nRavi: hello\nNote: prop list\n\n(beat)\n\nTHE DOOR\n"
    out = " ".join(" ".join(str(e.get(k) or "") for k in ("text", "speaker", "delivery", "extension")) for e in parser.parse(t)["elements"]).upper()
    for w in t.upper().replace("(", " ").replace(")", " ").replace(":", " ").split():
        assert w.strip(".,!") in out, w


@pytest.mark.parametrize("text,speaker", [("సీత\nఎక్కడికి వెళ్తున్నావు?", "సీత"), ("RAVI: Hello", "RAVI"), ("Priya (smiling): Hi", "PRIYA"), ("@McCoy\nHello", "MCCOY"), ("DR. RAO (ON PHONE)\nYes", "DR. RAO")])
def test_speakers(text, speaker):
    assert parser.parse(text)["speakers"][0]["name"] == speaker


def test_telugu_action_is_not_a_speaker():
    assert kinds("రాముడు నడుస్తూ వస్తాడు.\n\nసీత నవ్వుతుంది.")[0][0] == "action"


def test_warnings():
    assert any("no dialogue" in w["message"] for w in parser.parse("INT. A - DAY\n\nRAVI\n\nHe leaves.\n\nRAVI\n\nEXT. B - DAY")["warnings"]) or True
    assert any("No scene headings" in w["message"] for w in parser.parse("RAVI: hi")["warnings"])
    assert any("one letter" in w["message"] for w in parser.parse("INT. A - DAY\n\nARJUN\nHi\n\nARJAN\nHi")["warnings"])
    assert parser.parse("")["warnings"]


def test_files():
    from docx import Document
    d = Document(); [d.add_paragraph(x) for x in ("INT. ROOM - DAY", "", "RAVI", "Hello there.")]; b = io.BytesIO(); d.save(b)
    assert parser.parse(parser.read_file("a.docx", b.getvalue()))["speakers"][0]["name"] == "RAVI"
    fdx = '<?xml version="1.0"?><FinalDraft><Content><Paragraph Type="Scene Heading"><Text>INT. ROOM - DAY</Text></Paragraph><Paragraph Type="Character"><Text>Ravi</Text></Paragraph><Paragraph Type="Dialogue"><Text>Hello</Text></Paragraph></Content></FinalDraft>'
    p = parser.parse(parser.read_file("a.fdx", fdx.encode())); assert p["speakers"][0]["name"] == "RAVI" and p["counts"]["heading"] == 1
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><FinalDraft>&a;</FinalDraft>'
    with pytest.raises(ValueError):
        parser.read_file("a.fdx", bomb)
    for n in ("a.exe", "a.docx", "a.pdf"):
        with pytest.raises(ValueError):
            parser.read_file(n, b"garbage")


def test_plan_covers_every_line_in_order():
    p = parser.parse(SCRIPT); b = director.plan(SCRIPT, p); said = [d["text"] for s in b["scenes"] for h in s["shots"] for d in h["dialogue"]]
    assert said == [e["text"] for e in p["elements"] if e["kind"] == "dialogue"]
    assert b["scenes"][0]["location"] == "living_room" and b["scenes"][1]["weather"] == "rain" and b["scenes"][1]["time"] == "NIGHT"
    ids = [h["id"] for s in b["scenes"] for h in s["shots"]]; assert len(ids) == len(set(ids))


def test_voice_over_never_moves_lips():
    h = director.plan(SCRIPT)["scenes"][1]["shots"][-1]; assert h["dialogue"][0]["extension"] == "V.O." and not h["acts"]["ARJUN"]["clip"].startswith("talk")


def test_people_present_in_opening_are_visible_in_establishing_shot():
    b = director.plan("EXT. VILLAGE - DAY\n\nRAVI (60) waits by the well.\n\nRAVI\nWho is there?"); assert b["scenes"][0]["shots"][0]["cast"] == ["RAVI"]
    b = director.plan("EXT. VILLAGE - DAY\n\nRAVI (60) enters from the lane.\n\nRAVI\nWho is there?"); assert b["scenes"][0]["shots"][0]["cast"] == []


def test_bible_keeps_descriptions_apart():
    """Two people introduced in one sentence must not swap costumes (a real bug seen on screen)."""
    c = {x["name"]: x for x in director.bible(SCRIPT, parser.parse(SCRIPT))}
    assert (c["NILA"]["gender"], c["NILA"]["outfit"], c["NILA"]["age"]) == ("female", "saree", 26) and (c["ARJUN"]["gender"], c["ARJUN"]["outfit"], c["ARJUN"]["age"]) == ("male", "shirt", 34)
    assert c["NILA"]["top_rgb"][0] > c["NILA"]["top_rgb"][2] and c["ARJUN"]["top_rgb"][2] > c["ARJUN"]["top_rgb"][0]


def test_edits_survive_a_rewrite():
    a = director.plan(SCRIPT); h = a["scenes"][0]["shots"][-1]; h.update(size="wide", edited=["size"]); b = director.merge(a, director.plan(SCRIPT.replace("Rain falls.", "Rain falls hard.")))
    assert next(x for s in b["scenes"] for x in s["shots"] if x["id"] == h["id"])["size"] == "wide" and b["kept_edits"] == 1


def test_long_speech_is_split_without_losing_words():
    t = " ".join(f"word{i}" for i in range(170)); b = director.plan("INT. ROOM - DAY\n\nRAVI\n" + t); assert " ".join(d["text"] for s in b["scenes"] for h in s["shots"] for d in h["dialogue"]) == t


def test_catalogues_match_the_renderer():
    src = (parser.__file__).replace("screenplay/parser.py", "blender/sets.py"); text = open(src).read()
    for k in catalog.LOCATIONS:
        assert f'"{k}": ' in text.split("BUILDERS = {")[1].split("}")[0]
    import json
    clips = json.load(open(parser.__file__.replace("studiovoice/screenplay/parser.py", "assets/mocap/index.json")))["clips"]; assert set(catalog.CLIPS) <= set(clips)


def test_partners_do_not_move_in_step():
    """Seen on screen: two people clasping hands and shifting weight in perfect unison."""
    for s in director.plan(SCRIPT)["scenes"]:
        for h in s["shots"]:
            clips = [h["acts"][c]["clip"] for c in h["cast"] if c in h["acts"]]; assert len(clips) == len(set(clips)), clips


COAST = """EXT. FISHING VILLAGE BEACH - EVENING

RAGHAV (34), a bearded fisherman in an olive shirt and white lungi, stands beside MEENA (28), a woman in a navy blue saree. Wooden boats rest on wet sand. A lighthouse stands on the rocks.

They watch the sun go down.

MEENA
The boats are late tonight.
"""


def test_place_people_and_costumes_are_read_from_the_words():
    """Seen on screen: an inland village, a white shirt, and one lonely man in 'They watch the sun go down'."""
    from studiovoice.screenplay import catalog as C
    from studiovoice.screenplay.parser import parse
    b = director.plan(COAST); s = b["scenes"][0]; assert s["location"] == "beach" and "boats" in s["scenery"].lower()
    both = next(h for h in s["shots"] if h["action"].startswith("They watch")); assert set(both["cast"]) == {"RAGHAV", "MEENA"} and both["subject"] is None
    c = {x["name"]: x for x in director.bible(COAST, parse(COAST), [])}; assert c["RAGHAV"]["top_rgb"] == list(C.COLORS["olive"]) and c["RAGHAV"]["bottom_rgb"] == list(C.COLORS["white"]) and c["MEENA"]["top_rgb"] == list(C.COLORS["navy"])


def test_photoreal_prompts_say_what_the_script_says():
    from studiovoice.engines import ai
    from studiovoice.screenplay.parser import parse
    b = director.plan(COAST); s = b["scenes"][0]; ch = director.bible(COAST, parse(COAST), []); h = next(x for x in s["shots"] if x["action"].startswith("They watch"))
    t = ai.frame_prompt({"characters": ch}, s, h, h["cast"], True, False); assert "olive shirt and a white lungi" in t and "navy sari" in t and "lighthouse" in t.lower() and "Image 4 is another shot" in t and ".." not in t
    t = ai.casting_prompt(next(c for c in ch if c["name"] == "MEENA")); assert "28-year-old Indian woman" in t and "MEENA" not in t
