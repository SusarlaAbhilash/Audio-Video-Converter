"""Single-owner sign-in: scrypt passwords, revocable server-side sessions, CSRF and throttling."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import settings
from ..store.db import db, now

router = APIRouter(prefix="/api/auth")
WINDOW, ATTEMPTS = 900, 5


def hash_password(p: str, n=2 ** 15) -> str:
    salt = os.urandom(16); return f"scrypt${n}$8$1${base64.b64encode(salt).decode()}${base64.b64encode(hashlib.scrypt(p.encode(), salt=salt, n=n, r=8, p=1, maxmem=2 ** 27, dklen=32)).decode()}"


def verify_password(p: str, stored: str) -> bool:
    try:
        _, n, r, q, salt, want = stored.split("$"); n, r, q = int(n), int(r), int(q)
        if not (2 ** 14 <= n <= 2 ** 17 and n & (n - 1) == 0 and r == 8 and q == 1):
            return False
        hexed = len(salt) == 32 and len(want) == 128        # format written by StudioVoice 1.x
        salt, want = (bytes.fromhex(salt), bytes.fromhex(want)) if hexed else (base64.b64decode(salt), base64.b64decode(want))
        return hmac.compare_digest(hashlib.scrypt(p.encode(), salt=salt, n=n, r=r, p=q, maxmem=2 ** 28, dklen=len(want)), want)
    except (ValueError, TypeError):
        return False


def _key():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"sv-seal" + settings().session_secret.encode()).digest()))


def seal(v: str) -> str:
    return _key().encrypt(v.encode()).decode()


def unseal(v: str) -> str:
    from cryptography.fernet import InvalidToken
    try:
        return _key().decrypt(v.encode()).decode()
    except InvalidToken:                                    # session secret was rotated: ask for the key again
        return ""


def sign(sid: str) -> str:
    return hmac.new(settings().session_secret.encode(), sid.encode(), hashlib.sha256).hexdigest()


def h(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def session(request: Request) -> dict | None:
    c = request.cookies.get("sv_session", ""); sid, _, sig = c.partition(".")
    if not sid or not hmac.compare_digest(sig, sign(sid)):
        return None
    s = db().get("sessions", h(sid))
    if not s or s["expires"] < now() or s["owner"] != settings().owner_id:
        return None
    return s


def owner(request: Request) -> str:
    s = session(request)
    if not s:
        raise HTTPException(401, "Please sign in.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        t = request.headers.get("x-csrf-token", "")
        if not t or not hmac.compare_digest(h(t), s["csrf"]):
            raise HTTPException(403, "Your session token is out of date. Reload the page.")
    return s["owner"]


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


def _client(request: Request) -> str:
    return h("login|" + settings().owner_email)              # one owner: throttle the account itself


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    bad = settings().problems()
    if bad:
        raise HTTPException(503, "Sign-in is not configured on this server.")
    k = _client(request); a = db().get("login_attempts", k) or {"n": 0, "since": now()}
    if now() - a["since"] > WINDOW:
        a = {"n": 0, "since": now()}
    if a["n"] >= ATTEMPTS:
        wait = int(WINDOW - (now() - a["since"])) + 1; raise HTTPException(429, f"Too many attempts. Try again in {wait // 60 + 1} minutes.", headers={"Retry-After": str(wait)})
    good = verify_password(body.password, settings().password_hash); same = hmac.compare_digest(body.email.strip().lower().encode(), settings().owner_email.encode())
    if not (good and same):
        def bump(d):
            d = d if d and now() - d["since"] <= WINDOW else {"id": k, "n": 0, "since": now()}; d["n"] += 1; return d
        db().update("login_attempts", k, bump); raise HTTPException(401, "That email or password is not right.")
    db().delete("login_attempts", k); sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32); ttl = settings().session_ttl
    db().put("sessions", h(sid), {"id": h(sid), "owner": settings().owner_id, "csrf": h(csrf), "created": now(), "expires": now() + ttl})
    sec = settings().cookie_secure; response.set_cookie("sv_session", f"{sid}.{sign(sid)}", max_age=ttl, httponly=True, secure=sec, samesite="lax", path="/"); response.set_cookie("sv_csrf", csrf, max_age=ttl, httponly=False, secure=sec, samesite="lax", path="/")
    return {"signed_in": True, "email": settings().owner_email}


@router.get("/session")
def current(request: Request):
    s = session(request); return {"signed_in": bool(s), "email": settings().owner_email if s else None, "configured": not settings().problems()}


@router.post("/logout")
def logout(request: Request, response: Response):
    s = session(request)
    if s:
        owner(request); db().delete("sessions", s["id"])
    response.delete_cookie("sv_session", path="/"); response.delete_cookie("sv_csrf", path="/"); return {"signed_in": False}
