"""Private media storage: local disk or Google Cloud Storage behind one interface."""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
from pathlib import Path

from ..config import settings

SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.\-]*$")


def check(key: str) -> str:
    if not SAFE.match(key) or ".." in key or "//" in key:
        raise ValueError("Invalid storage key")
    return key


class Local:
    def __init__(self):
        self.root = settings().data_dir / "media"; self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key):
        return self.root / check(key)

    def put(self, key, src):
        p = self.path(key); p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".part{os.getpid()}"); shutil.copyfile(src, tmp); os.replace(tmp, p)

    def get(self, key, dest):
        p = self.path(key)
        if not p.is_file():
            raise FileNotFoundError(f"Media {key} is missing from storage")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        if Path(dest).exists():
            Path(dest).unlink()
        try:
            os.link(p, dest)
        except OSError:
            shutil.copyfile(p, dest)

    def exists(self, key):
        return self.path(key).is_file()

    def size(self, key):
        return self.path(key).stat().st_size

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix):
        shutil.rmtree(self.path(prefix.rstrip("/")), ignore_errors=True)

    def read_range(self, key, start, end, chunk=1 << 20):
        with open(self.path(key), "rb") as fh:
            fh.seek(start); left = end - start + 1
            while left > 0:
                b = fh.read(min(chunk, left))
                if not b:
                    return
                left -= len(b); yield b

    def signed_url(self, key, name, seconds=900):
        return None                                         # served through the authenticated API

    def upload_session(self, key, content_type, origin):
        return None


class GCS:
    def __init__(self, client=None):
        if client is None:
            from google.cloud import storage
            client = storage.Client(project=settings().gcp_project or None)
        self.bucket = client.bucket(settings().bucket)

    def _b(self, key):
        return self.bucket.blob("studiovoice/v2/" + check(key))

    def put(self, key, src):
        self._b(key).upload_from_filename(str(src), timeout=1800)

    def get(self, key, dest):
        b = self._b(key)
        if not b.exists():
            raise FileNotFoundError(f"Media {key} is missing from storage")
        Path(dest).parent.mkdir(parents=True, exist_ok=True); b.download_to_filename(str(dest), timeout=1800)

    def exists(self, key):
        return self._b(key).exists()

    def size(self, key):
        b = self._b(key); b.reload(); return b.size

    def delete(self, key):
        b = self._b(key)
        if b.exists():
            b.delete()

    def delete_prefix(self, prefix):
        for b in self.bucket.list_blobs(prefix="studiovoice/v2/" + check(prefix)):
            b.delete()

    def read_range(self, key, start, end, chunk=4 << 20):
        b = self._b(key)
        while start <= end:
            stop = min(end, start + chunk - 1); yield b.download_as_bytes(start=start, end=stop); start = stop + 1

    def signed_url(self, key, name, seconds=900):
        try:
            return self._b(key).generate_signed_url(version="v4", expiration=dt.timedelta(seconds=seconds), method="GET",
                                                    response_disposition=f'inline; filename="{name}"')
        except Exception:                                   # no signing identity: fall back to proxying
            return None

    def upload_session(self, key, content_type, origin):
        return self._b(key).create_resumable_upload_session(content_type=content_type, origin=origin)


_store = None


def blobs():
    global _store
    if _store is None:
        _store = GCS() if settings().storage == "gcs" else Local()
    return _store


def reset():
    global _store
    _store = None
