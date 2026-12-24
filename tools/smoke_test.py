"""Checks a running StudioVoice from the outside: sign-in, storyboard, speech and one real rendered frame.

    STUDIOVOICE_TEST_PASSWORD=... python tools/smoke_test.py https://address owner@example.com

Uses only the standard library. It creates one film and deletes it again. The password is read from the
environment or typed at a prompt, never passed on the command line.
"""
import getpass
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request


def main(base: str, email: str) -> None:
    jar = http.cookiejar.CookieJar(); web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(method, path, body=None, raw=False, timeout=180):
        head = {"Content-Type": "application/json", "Origin": base}; head.update({"X-CSRF-Token": c.value for c in jar if c.name.endswith("sv_csrf")})
        q = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), head, method=method)
        try:
            with web.open(q, timeout=timeout) as r:
                d = r.read(); return d if raw else json.loads(d or b"null")
        except urllib.error.HTTPError as e:
            sys.exit(f"FAILED {method} {path}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}")

    def step(name, t=[time.time()]):
        print(f"ok  {name} ({time.time() - t[0]:.0f} s)", flush=True); t[0] = time.time()
    call("GET", "/api/health"); step("service answers")
    page = call("GET", "/", raw=True); assert b"root" in page; step("website is served")
    call("POST", "/api/auth/login", {"email": email, "password": os.environ.get("STUDIOVOICE_TEST_PASSWORD") or getpass.getpass()}); step("owner can sign in")
    p = call("POST", "/api/projects", {"name": "Smoke test", "sample": True})["id"]
    try:
        b = call("POST", f"/api/projects/{p}/storyboard", {})["storyboard"]; assert b["shot_count"] >= 8; step(f"storyboard made, {b['shot_count']} shots")
        jobs = {"still": {"shot": b["scenes"][1]["shots"][1]["id"], "aspects": ["2.39"], "resolution": "720p", "quality": "draft", "format": "jpg", "look": "realistic"}, "audio": {}}
        for kind, options in jobs.items():
            j = call("POST", f"/api/projects/{p}/jobs", {"kind": kind, "options": options})["id"]; end = time.time() + 1500
            while (d := call("GET", f"/api/jobs/{j}"))["status"] == "running":
                if time.time() > end:
                    sys.exit(f"FAILED {kind}: still {d['stage_label']} after 25 minutes. Is the worker running?")
                time.sleep(3)
            if d["status"] != "done":
                sys.exit(f"FAILED {kind}: {d['error']}")
            step({"still": "worker rendered a frame", "audio": "worker recorded the dialogue"}[kind])
        files = {m["kind"]: m for m in call("GET", f"/api/projects/{p}/media")}
        assert call("GET", files["image"]["url"] + "?download=true", raw=True)[:2] == b"\xff\xd8" and call("GET", files["audio"]["url"] + "?download=true", raw=True)[:4] in (b"RIFF", b"RF64"); step("files download intact")
    finally:
        call("DELETE", f"/api/projects/{p}")
    step("test film deleted"); print("PASSED")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1].rstrip("/"), sys.argv[2])
