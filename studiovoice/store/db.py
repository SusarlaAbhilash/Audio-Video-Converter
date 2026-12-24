"""Small document store with two interchangeable back ends: SQLite (single node) and Firestore (cloud).

Only equality filters are offered on purpose: they behave identically on both and need no
composite Firestore indexes. Work claiming uses an atomic read-modify-write, so several workers
can poll the same queue safely and duplicate delivery cannot happen.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable

from ..config import settings


def now() -> float:
    return round(time.time(), 3)


def new_id(prefix="") -> str:
    return prefix + uuid.uuid4().hex[:16]


class SQLite:
    def __init__(self):
        path = settings().data_dir; path.mkdir(parents=True, exist_ok=True)
        self.path, self.local = str(path / "studiovoice.db"), threading.local()
        self._c().executescript("""CREATE TABLE IF NOT EXISTS docs(col TEXT, id TEXT, body TEXT NOT NULL, PRIMARY KEY(col, id));
            CREATE INDEX IF NOT EXISTS d_project ON docs(col, json_extract(body,'$.project'));
            CREATE INDEX IF NOT EXISTS d_prod ON docs(col, json_extract(body,'$.production'));
            CREATE INDEX IF NOT EXISTS d_status ON docs(col, json_extract(body,'$.status'));""")

    def _c(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = self.local.c = sqlite3.connect(self.path, timeout=60, isolation_level=None)
            c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL")
        return c

    def get(self, col, id):
        r = self._c().execute("SELECT body FROM docs WHERE col=? AND id=?", (col, id)).fetchone()
        return json.loads(r[0]) if r else None

    def put(self, col, id, doc):
        self._c().execute("INSERT INTO docs VALUES(?,?,?) ON CONFLICT(col,id) DO UPDATE SET body=excluded.body", (col, id, json.dumps(doc, ensure_ascii=False)))
        return doc

    def create(self, col, id, doc) -> bool:
        return self._c().execute("INSERT OR IGNORE INTO docs VALUES(?,?,?)", (col, id, json.dumps(doc, ensure_ascii=False))).rowcount == 1

    def update(self, col, id, fn: Callable[[dict | None], dict | None]):
        c = self._c(); c.execute("BEGIN IMMEDIATE")
        try:
            doc = fn(self.get(col, id))
            if doc is not None:
                self.put(col, id, doc)
            c.execute("COMMIT")
            return doc
        except BaseException:
            c.execute("ROLLBACK"); raise

    def delete(self, col, id):
        self._c().execute("DELETE FROM docs WHERE col=? AND id=?", (col, id))

    def query(self, col, limit=None, **eq) -> list[dict]:
        sql, args = "SELECT body FROM docs WHERE col=?", [col]
        for k, v in eq.items():
            if not k.isidentifier():
                raise ValueError("bad field name")
            sql += f" AND json_extract(body,'$.{k}')=?"; args.append(v)
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [json.loads(r[0]) for r in self._c().execute(sql, args)]


class Firestore:
    def __init__(self, client=None):
        from google.cloud import firestore
        self.fs = firestore
        self.client = client or firestore.Client(project=settings().gcp_project or None)

    def _ref(self, col, id):
        return self.client.collection(settings().prefix + col).document(id)

    def get(self, col, id):
        s = self._ref(col, id).get()
        return s.to_dict() if s.exists else None

    def put(self, col, id, doc):
        self._ref(col, id).set(doc); return doc

    def create(self, col, id, doc) -> bool:
        from google.api_core.exceptions import AlreadyExists, Conflict
        try:
            self._ref(col, id).create(doc); return True
        except (AlreadyExists, Conflict):
            return False

    def update(self, col, id, fn):
        ref = self._ref(col, id)

        @self.fs.transactional
        def run(tx):
            s = ref.get(transaction=tx); doc = fn(s.to_dict() if s.exists else None)
            if doc is not None:
                tx.set(ref, doc)
            return doc
        return run(self.client.transaction())

    def delete(self, col, id):
        self._ref(col, id).delete()

    def query(self, col, limit=None, **eq):
        from google.cloud.firestore_v1.base_query import FieldFilter
        q = self.client.collection(settings().prefix + col)
        for k, v in eq.items():
            q = q.where(filter=FieldFilter(k, "==", v))
        if limit:
            q = q.limit(limit)
        return [s.to_dict() for s in q.stream()]


_db = None
_lock = threading.Lock()


def db():
    global _db
    with _lock:
        if _db is None:
            _db = Firestore() if settings().database == "firestore" else SQLite()
    return _db


def reset():
    global _db
    _db = None


def patch(col: str, id: str, **fields: Any) -> dict | None:
    def fn(d):
        if d is None:
            return None
        d.update(fields); d["updated"] = now(); return d
    return db().update(col, id, fn)
