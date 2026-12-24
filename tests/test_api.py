import io
import json

import numpy as np

from tests.conftest import PASSWORD, SCRIPT


def film(client, script=SCRIPT):
    p = client.post("/api/projects", json={"name": "T"}).json(); client.put(f"/api/projects/{p['id']}", json={"script": script, "script_rev": 0}); return client.post(f"/api/projects/{p['id']}/storyboard", json={}).json()


def test_everything_needs_sign_in(anon):
    from studiovoice.api.app import app
    n = 0; free = {"/api/health", "/api/auth/login", "/api/auth/session", "/api/auth/logout"}
    for path, methods in app.openapi()["paths"].items():
        for m in methods:
            if path not in free:
                for k, v in {"{pid}": "p", "{sid}": "s", "{mid}": "m", "{jid}": "j", "{name}": "sarvam", "{lang}": "te"}.items():
                    path = path.replace(k, v)
                n += 1
                assert anon.request(m.upper(), path, json={} if m != "get" else None).status_code == 401, (m, path)
    assert n >= 30


def test_sign_in_lifecycle(anon):
    assert anon.post("/api/auth/login", json={"email": "x@example.com", "password": PASSWORD}).status_code == 401
    r = anon.post("/api/auth/login", json={"email": "Owner@Example.com", "password": PASSWORD}); assert r.status_code == 200 and "httponly" in r.headers.get_list("set-cookie")[0].lower() and "samesite=lax" in r.headers.get_list("set-cookie")[0].lower()
    old = dict(anon.cookies); assert anon.post("/api/projects", json={"name": "a"}).status_code == 403         # no CSRF header
    h = {"X-CSRF-Token": anon.cookies["sv_csrf"]}; assert anon.post("/api/projects", json={"name": "a"}, headers=h).status_code == 201; assert anon.post("/api/auth/logout", headers=h).status_code == 200
    anon.cookies.clear(); [anon.cookies.set(k, v) for k, v in old.items()]; assert anon.get("/api/projects").status_code == 401                       # copied cookie is dead


def test_throttle_and_tampering(anon):
    for _ in range(5):
        assert anon.post("/api/auth/login", json={"email": "owner@example.com", "password": "nope"}).status_code == 401
    r = anon.post("/api/auth/login", json={"email": "owner@example.com", "password": PASSWORD}); assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    anon.cookies.set("sv_session", "abc.def"); assert anon.get("/api/projects").status_code == 401


def test_keys_are_encrypted_and_never_returned(client, env):
    k = "sk-very-secret-value-123"; r = client.put("/api/settings/keys/sarvam", json={"value": k}); assert r.json()["keys"]["sarvam"] is True and k not in r.text and k not in client.get("/api/settings").text and k.encode() not in b"".join(f.read_bytes() for f in env.data_dir.glob("studiovoice.db*"))
    assert client.delete("/api/settings/keys/sarvam").json()["keys"]["sarvam"] is False


def test_script_conflict_between_devices(client):
    p = client.post("/api/projects", json={"name": "A"}).json(); u = f"/api/projects/{p['id']}"; assert client.put(u, json={"script": "one", "script_rev": 0}).json()["script_rev"] == 1; assert client.put(u, json={"script": "two", "script_rev": 0}).status_code == 409 and client.get(u).json()["script"] == "one"


def test_storyboard_edits_validate_and_persist(client):
    p = film(client); h = p["storyboard"]["scenes"][0]["shots"][0]; u = f"/api/projects/{p['id']}/shots/{h['id']}"
    assert client.patch(u, json={"changes": {"size": "banana"}}).status_code == 422 and client.patch(u, json={"changes": {"cast": ["GHOST"]}}).status_code == 422; assert client.patch(u, json={"changes": {"size": "close_up", "seconds": 5}}).json()["size"] == "close_up"
    q = client.post(f"/api/projects/{p['id']}/storyboard", json={}).json(); s = q["storyboard"]["scenes"][0]["shots"][0]; assert (s["size"], s["seconds"]) == ("close_up", 5) and q["storyboard"]["kept_edits"] == 1
    sc = p["storyboard"]["scenes"][0]["id"]; assert client.patch(f"/api/projects/{p['id']}/scenes/{sc}", json={"changes": {"location": "beach"}}).json()["interior"] is False


def test_uploads_are_checked_by_content(client):
    import cv2
    p = client.post("/api/projects", json={"name": "A"}).json()["id"]; up = lambda kind, name, data: client.post(f"/api/projects/{p}/media", data={"kind": kind}, files={"file": (name, data)})
    assert up("image", "x.png", b"<script>").status_code == 422 and up("image", "x.svg", b"<svg/>").status_code == 422 and up("model", "x.glb", b"nope").status_code == 422 and up("audio", "x.wav", b"nope").status_code == 422
    png = cv2.imencode(".png", np.zeros((40, 60, 3), np.uint8))[1].tobytes(); m = up("image", "../../evil name.png", png).json(); assert m["meta"]["width"] == 60 and "/" not in m["name"]
    r = client.get(m["url"], headers={"Range": "bytes=0-9"}); assert r.status_code == 206 and r.content == png[:10] and r.headers["content-range"].endswith(str(len(png))); assert client.get(m["url"], headers={"Range": "bytes=999999-"}).status_code == 416
    b = film(client); sc = b["storyboard"]["scenes"][0]["id"]; assert client.patch(f"/api/projects/{b['id']}/scenes/{sc}", json={"changes": {"artwork": m["key"]}}).status_code == 422                 # another film's picture
    assert client.delete(f"/api/media/{m['id']}").status_code == 204 and client.get(m["url"]).status_code == 404


def test_clear_refusals(client, fakes):
    p = client.post("/api/projects", json={"name": "A"}).json()["id"]; go = lambda **o: client.post(f"/api/projects/{p}/jobs", json={"kind": "movie", "options": o}); assert "storyboard" in go().json()["detail"]
    p = film(client)["id"]; r = go(); assert r.status_code == 422 and "Sarvam" in r.json()["detail"]; assert "provider key" in go(look="ai", subtitles=[]).json()["detail"] and "artwork" in go(look="artwork", subtitles=[]).json()["detail"] and "Frame rate" in go(fps=23, subtitles=[]).json()["detail"]
    client.put("/api/settings/keys/ai_video", json={"value": "fal-key-123456"}); assert "monthly limit" in go(look="ai", subtitles=[]).json()["detail"]


def test_import_and_static(client):
    r = client.post("/api/import-script", files={"file": ("a.txt", io.BytesIO(SCRIPT.encode()))}); assert r.json()["script"] == SCRIPT; assert client.post("/api/import-script", files={"file": ("a.zip", b"PK")}).status_code == 422; assert client.get("/api/nothing").status_code == 404
    h = client.get("/api/health").headers; assert h["x-frame-options"] == "DENY" and "default-src 'self'" in h["content-security-policy"]; assert b"root:" not in client.get("/..%2f..%2f..%2fetc/passwd").content


def test_delete_film_removes_everything(client, env):
    p = film(client)["id"]; assert client.delete(f"/api/projects/{p}").status_code == 204 and client.get(f"/api/projects/{p}").status_code == 404 and not (env.data_dir / "media/projects" / p).exists()


def test_firestore_adapter_matches_sqlite(env, monkeypatch):
    """Same contract on the cloud adapter, exercised against an in-memory stand-in for the client."""
    from studiovoice.store.db import Firestore
    data = {}

    class Snap:
        def __init__(self, v): self.v = v; self.exists = v is not None
        def to_dict(self): return json.loads(json.dumps(self.v))

    class Ref:
        def __init__(self, k): self.k = k
        def get(self, transaction=None): return Snap(data.get(self.k))
        def set(self, v): data[self.k] = v
        def create(self, v):
            from google.api_core.exceptions import AlreadyExists
            if self.k in data: raise AlreadyExists("x")
            data[self.k] = v
        def delete(self): data.pop(self.k, None)

    class Q:
        def __init__(self, c, f=(), n=None): self.c, self.f, self.n = c, f, n
        def document(self, i): return Ref((self.c, i))
        def where(self, filter): return Q(self.c, (*self.f, (filter.field_path, filter.value)), self.n)
        def limit(self, n): return Q(self.c, self.f, n)
        def stream(self): return [Snap(v) for (c, _), v in list(data.items()) if c == self.c and all(v.get(a) == b for a, b in self.f)][: self.n]

    class Tx:
        def set(self, ref, v): ref.set(v)

    class Client:
        def collection(self, c): return Q(c)
        def transaction(self): return Tx()
    f = Firestore(Client()); monkeypatch.setattr(f, "fs", type("X", (), {"transactional": staticmethod(lambda fn: fn)})); assert f.create("t", "a", {"id": "a", "status": "q"}) and not f.create("t", "a", {}) and f.get("t", "a")["status"] == "q"; f.update("t", "a", lambda d: {**d, "status": "r"}); assert f.query("t", status="r")[0]["id"] == "a" and f.query("t", status="q") == []; f.delete("t", "a"); assert f.get("t", "a") is None


def test_version_one_password_hash_still_works():
    import hashlib

    from studiovoice.api.auth import verify_password
    salt = b"0123456789abcdef"; h = "scrypt$16384$8$1$" + salt.hex() + "$" + hashlib.scrypt(b"old password 123", salt=salt, n=2 ** 14, r=8, p=1, dklen=64).hex()
    assert verify_password("old password 123", h) and not verify_password("other", h) and not verify_password("x", "scrypt$999999999$8$1$aa$bb")


def test_worker_wakes_once(env, monkeypatch):
    from studiovoice import pipeline as PL
    from studiovoice.store.db import db, now
    calls = []; c = type("C", (), {"post": lambda s, u, **k: calls.append(u) or type("R", (), {"status_code": 200})()})(); assert PL.wake_worker(c) is False
    monkeypatch.setenv("STUDIOVOICE_WORKER_JOB", "projects/p/locations/l/jobs/j"); assert PL.wake_worker(c) and not PL.wake_worker(c) and calls == ["https://run.googleapis.com/v2/projects/p/locations/l/jobs/j:run"]
    db().delete("stats", "wake"); db().put("workers", "a", {"id": "a", "seen": now(), "pools": []}); assert not PL.wake_worker(c)


def test_large_upload_goes_to_storage_and_is_checked(client, env, monkeypatch):
    from studiovoice.store.blobs import blobs
    p = client.post("/api/projects", json={"name": "A"}).json()["id"]; b = {"kind": "image", "name": "a.png", "size": 30_000_000}; assert client.post(f"/api/projects/{p}/media/session", json=b).json()["url"] is None
    monkeypatch.setattr(blobs(), "upload_session", lambda k, c, o: "https://storage.googleapis.com/x"); s = client.post(f"/api/projects/{p}/media/session", json=b).json(); assert client.post(f"/api/uploads/{s['id']}/complete").status_code == 422
    f = env.data_dir / "x"; f.write_bytes(b"not a picture"); blobs().put(f"projects/{p}/incoming/{s['id']}.png", f); assert client.post(f"/api/uploads/{s['id']}/complete").status_code == 422 and not blobs().exists(f"projects/{p}/incoming/{s['id']}.png")
    assert client.post(f"/api/projects/{p}/media/session", json={**b, "size": 10 ** 13}).status_code == 413
