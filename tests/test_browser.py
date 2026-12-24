"""Drives the real website in Chrome. Every control on every page must change what the server has stored."""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from conftest import PASSWORD, ROOT

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not (ROOT / "web/dist/index.html").exists(), reason="web interface is not built (npm --prefix web run build)")
TEMPORARY = {"Zoom", "Language to edit", "Add a built-in effect", "Include narration", "Format", "File"}       # deliberately not stored


@pytest.fixture
def page(tmp_path, pwhash):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    env = {**os.environ, "STUDIOVOICE_DATA_DIR": str(tmp_path), "STUDIOVOICE_OWNER_EMAIL": "owner@example.com", "STUDIOVOICE_ADMIN_PASSWORD_HASH": pwhash, "STUDIOVOICE_SESSION_SECRET": "b" * 48,
           "STUDIOVOICE_COOKIE_SECURE": "false", "PYTHONPATH": str(ROOT)}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "studiovoice.api.app:app", "--port", str(port), "--log-level", "warning"], env=env, cwd=ROOT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/api/health", timeout=1); break
            except OSError:
                time.sleep(.2)
        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch(channel="chrome", args=["--no-sandbox"])
            except pw.Error as e:
                pytest.skip(f"Chrome is not available: {e}"[:120])
            g = b.new_page(viewport={"width": 1440, "height": 1000}); g.problems = []
            g.on("pageerror", lambda e: g.problems.append(str(e)))
            g.on("response", lambda r: g.problems.append(f"{r.status} {r.request.method} {r.url}") if r.status >= 400 and "/auth/" not in r.url else None)
            g.goto(url); g.fill("input[name=email]", "owner@example.com"); g.fill("input[name=password]", PASSWORD); g.click("button[type=submit]")
            g.click("text=Open the sample film"); g.wait_for_selector(".paper"); g.film = re.search(r"#/(\w+)", g.url).group(1)
            yield g
            b.close()
    finally:
        server.terminate(); server.wait(10)


def stored(g) -> str:
    g.wait_for_selector(".lights [role=status]:text-is('Saved')"); g.wait_for_timeout(120)
    d = g.evaluate("async id => (await fetch('/api/projects/' + id)).json()", g.film); d.pop("updated", None)
    return json.dumps(d, sort_keys=True)


def tab(g, name):
    g.click(f'.bar [role=tab]:text-is("{name}")'); g.wait_for_selector(f'h1:text-is("{name}")')


CONTROLS = "main select, main input[type=range], main input[type=checkbox], main input[type=number], main input[type=color], main input[type=text], main textarea:not(.paper)"
LABEL = "e => e.getAttribute('aria-label') || (e.labels && e.labels[0] ? (e.labels[0].querySelector('span')?.firstChild?.textContent || e.labels[0].textContent) : '')"


def controls(g):
    return g.evaluate("sel => [...document.querySelectorAll(sel)].filter(e => e.offsetParent && !e.disabled).map(e => [(" + LABEL + ")(e), e.type === 'checkbox' ? e.checked : e.value])", CONTROLS)


def change(g, el, kind):
    """Operate the control the way a person would. Returns False when there is nothing else to choose."""
    if kind == "select-one":
        opts = el.evaluate("e => [...e.options].filter(o => !o.disabled).map(o => o.value)"); now = el.input_value(); rest = [o for o in opts if o != now]
        if not rest:
            return False
        el.select_option(rest[-1])
    elif kind == "checkbox":
        el.click()
    elif kind == "range":
        now = float(el.input_value()); el.focus(); el.press("ArrowRight")
        if float(el.input_value()) == now:
            el.press("ArrowLeft")
        el.evaluate("e => e.blur()")
    elif kind == "number":
        el.fill("7" if el.input_value() != "7" else "8"); el.evaluate("e => e.blur()")
    elif kind == "color":
        el.evaluate("e => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, '#336699'); e.dispatchEvent(new Event('input', { bubbles: true })) }"); el.focus(); el.evaluate("e => e.blur()")
    else:
        el.fill((el.input_value() + " పరీక్ష test").strip()); el.evaluate("e => e.blur()")
    return True


def exercise(g, skip=()):
    """Change every control in turn; each change must alter the stored film."""
    dead, tried, seen, i = [], 0, stored(g), 0
    while True:
        els = [e for e in g.query_selector_all(CONTROLS) if e.is_visible() and e.is_enabled()]
        if i >= len(els):
            break
        el = els[i]; i += 1
        label, kind = el.evaluate(LABEL).strip(), el.evaluate("e => e.type")
        if label in TEMPORARY or label in skip or not change(g, el, kind):
            continue
        g.wait_for_timeout(150); after = stored(g); tried += 1
        if after == seen:
            g.wait_for_timeout(1500); after = stored(g)
        if after == seen:
            dead.append(f"{label} ({kind})")
        seen = after
    assert not dead, f"controls that changed nothing: {dead}"
    return tried


def reload_keeps(g, name, before=lambda: None):
    was = [c for c in controls(g) if c[0].strip() not in TEMPORARY]
    g.reload(); g.wait_for_selector(f'h1:text-is("{name}")'); before(); g.wait_for_timeout(500)
    assert [c for c in controls(g) if c[0].strip() not in TEMPORARY] == was, f"{name}: a value was lost on reload"


def test_every_control_reaches_the_server(page):
    g = page; g.set_default_timeout(15000); n = {}
    n["Script"] = exercise(g)
    g.click("text=Create storyboard"); g.wait_for_selector('h1:text-is("Storyboard")')
    g.click(".shot >> nth=2"); g.wait_for_selector("aside >> text=Focus on")
    n["Storyboard"] = exercise(g, skip={"Leave out of the film"}); reload_keeps(g, "Storyboard", lambda: g.click(".shot >> nth=2"))
    tab(g, "Cast"); n["Cast"] = exercise(g); reload_keeps(g, "Cast")
    tab(g, "Sound"); g.select_option('[aria-label="Add a built-in effect"]', index=1); g.wait_for_selector("aside [role=slider]")
    n["Sound"] = exercise(g, skip={"Pause between lines"})
    dial = g.query_selector('aside [role=slider]'); before = stored(g)
    if dial:
        dial.focus(); dial.press("ArrowRight"); g.wait_for_timeout(1000); assert stored(g) != before
    tab(g, "Edit"); g.click(".clip >> nth=1"); n["Edit"] = exercise(g, skip={"Leave out of the film"})
    before = stored(g); g.click("text=Move later"); g.wait_for_timeout(1000); assert stored(g) != before
    g.click("text=Back to script order"); g.wait_for_timeout(1000)
    tab(g, "Subtitles"); g.select_option('[aria-label="Language to edit"]', "te"); n["Subtitles"] = exercise(g)
    tab(g, "Master"); g.click("label:has-text(\"2.39\")"); g.wait_for_timeout(800)              # the last format cannot be unticked
    n["Master"] = exercise(g, skip={"Resolution"}); reload_keeps(g, "Master")
    before = stored(g); g.get_by_label("Resolution").first.select_option("4k_uhd"); g.wait_for_timeout(1000); assert stored(g) != before
    print("controls exercised:", n); assert sum(n.values()) > 90
    assert not g.problems, g.problems


def test_making_cancelling_and_resuming_a_film(page):
    g = page; g.set_default_timeout(15000)
    g.click("text=Create storyboard"); g.wait_for_selector('h1:text-is("Storyboard")')
    if not (ROOT / "models").exists():
        pytest.skip("built-in voices are not downloaded")
    tab(g, "Master"); g.click("text=Make the movie"); g.wait_for_selector(".job >> text=Waiting for the renderer")
    assert g.is_disabled("aside .btn.go"); g.click(".job >> text=Details"); g.wait_for_selector("dialog[open] table >> text=speech"); g.click("dialog >> text=Close")
    g.click(".job >> text=Cancel"); g.wait_for_selector(".job >> text=Cancelled"); g.click(".job >> text=Continue from here"); g.wait_for_selector(".job >> text=Waiting for the renderer")
    g.click(".job >> text=Cancel"); g.wait_for_selector(".job >> text=Cancelled")
    g.click("text=Export still"); g.wait_for_selector(".job b:text-is('Still')")
    tab(g, "Sound"); g.click("text=Record WAV"); g.wait_for_selector("text=Recording the voice track"); assert not g.problems, g.problems


def test_settings_keep_keys_secret(page):
    g = page; g.set_default_timeout(15000); g.click(".lights >> text=Settings"); secret = "sk-test-not-a-real-key-123"
    g.locator("dialog input[type=password]").first.fill(secret); g.locator("dialog >> button:text-is('Save')").first.click(); g.wait_for_selector("text=A key is saved")
    body = g.evaluate("async () => JSON.stringify(await (await fetch('/api/settings')).json())"); assert secret not in body and secret not in g.content()
    g.fill('[aria-label="Word"]', "Nila"); g.fill('[aria-label="Say it like"]', "Neela"); g.click("dialog >> button:text-is('Add')"); g.wait_for_selector("dialog td:text-is('Neela')")
    g.locator("dialog >> button:text-is('Remove')").first.click(); g.wait_for_selector("text=Unlocks studio-quality Telugu"); assert not g.problems, g.problems


def test_photoreal_workflow_guides_the_owner(page):
    """Style, casting, frame approval and director's note are all there, and nothing paid starts without a key."""
    g = page; g.set_default_timeout(15000); g.click("text=Create storyboard"); g.wait_for_selector('h1:text-is("Storyboard")'); tab(g, "Master"); g.get_by_label("Style").select_option("ai"); stored(g); g.wait_for_selector("text=AI cost: up to $")
    tab(g, "Cast"); g.click("text=Cast four faces"); g.wait_for_selector("text=AI Cinema needs a provider key"); tab(g, "Storyboard"); g.wait_for_selector("text=Check these frames before making the movie"); g.click("text=Photograph all frames"); g.click(".shot >> nth=1")
    before = stored(g); g.fill('aside label:has-text("Director") + textarea, aside textarea', "Boats on wet sand"); g.locator("aside textarea").evaluate("e => e.blur()"); g.wait_for_timeout(1000); assert stored(g) != before and "Boats on wet sand" in stored(g)
    g.click("text=Try another version"); g.wait_for_timeout(1000); assert '"take": 1' in stored(g); assert all(x.startswith("422 POST") for x in g.problems), g.problems


def loaded(g, width):
    """The site's security policy forbids eval, which wait_for_function needs, so ask again and again instead."""
    for _ in range(75):
        if g.evaluate("() => document.querySelector('aside video')?.videoWidth") == width:
            return
        g.wait_for_timeout(200)
    raise AssertionError("the imported clip never became playable")


def test_importing_a_clip_from_another_app(page, tmp_path):
    """Button, picture, sound choice, speaking times, library reuse and removal, all through the page."""
    f = tmp_path / "Gemini clip.mp4"; subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24:d=6", "-f", "lavfi", "-i", "sine=f=500:d=6", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f)], check=True)
    g = page; g.set_default_timeout(15000); g.click("text=Create storyboard"); g.wait_for_selector('h1:text-is("Storyboard")'); n = g.locator(".shot").evaluate_all("e => e.findIndex(x => /^[A-Z]+: /.test(x.querySelector('p').textContent))"); card = g.locator(".shot").nth(n); card.click()
    with g.expect_file_chooser() as c:
        g.click("aside >> button:text-is('Import clip')")
    c.value.set_files(str(f)); g.wait_for_selector("aside video"); loaded(g, 640); g.wait_for_selector(".shot[aria-pressed=true] >> text=Imported clip"); g.wait_for_selector(".shot[aria-pressed=true] img")
    if os.environ.get("STUDIOVOICE_SHOTS"):
        g.screenshot(path=os.environ["STUDIOVOICE_SHOTS"])
    assert '"sound": "clip"' in stored(g) and g.locator("aside >> text=Camera move").count() == 0
    g.get_by_label("Speaking starts (s)").fill("1.5"); g.get_by_label("Speaking starts (s)").press("Enter"); g.wait_for_timeout(1200); assert '"say": [1.5,' in stored(g)
    assert exercise(g, skip={"Speaking starts (s)", "Leave out of the film"}) > 5; assert '"sound": "voices"' in stored(g) and '"fit": "fit"' in stored(g)
    g.click("aside >> text=Remove clip"); g.wait_for_selector("aside >> button:text-is('Import clip')"); g.wait_for_selector("aside >> text=Camera move"); assert '"clip": null' in stored(g)
    g.get_by_label("Or use a clip from the library").select_option(label="Gemini clip.mp4"); g.wait_for_selector("aside video"); tab(g, "Edit"); g.wait_for_selector("aside video"); tab(g, "Master"); g.wait_for_selector("text=1 imported clip"); assert not g.problems, g.problems
