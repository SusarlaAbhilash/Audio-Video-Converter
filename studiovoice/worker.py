"""Worker process: python -m studiovoice.worker [--drain]"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import socket
import threading
import time
import uuid

from . import pipeline as PL
from .config import settings
from .engines.blender3d import Cancelled
from .store.db import db, now, patch

LOG = logging.getLogger("studiovoice.worker")


def over_budget() -> bool:
    u = db().get("usage", "render-" + time.strftime("%Y-%m-%d")) or {}
    return u.get("minutes", 0) >= settings().daily_render_minutes


def run_one(worker: str, stop: threading.Event, pools=None) -> bool:
    pools = pools or settings().worker_pools
    if "render" in pools and over_budget():
        pools = tuple(p for p in pools if p != "render")
    task = PL.claim(worker, pools)
    if not task:
        return False
    work = settings().data_dir / "work" / f"{task['id']}-{uuid.uuid4().hex[:6]}"; work.mkdir(parents=True, exist_ok=True); t = time.time(); done = threading.Event()

    def heart():                                            # keeps the lease through long encodes
        while not done.wait(settings().lease_seconds / 4):
            PL.beat(task, worker)
    threading.Thread(target=heart, daemon=True).start(); LOG.info("start %s attempt %s", task["id"], task["attempt"])
    try:
        PL.HANDLERS[task["stage"]](PL.Ctx(task, worker, work, stop)); PL.finish(task, worker, time.time() - t); LOG.info("done %s in %.1fs", task["id"], time.time() - t)
    except Cancelled:
        if stop.is_set():                                   # shutting down: hand the task back untouched
            patch("tasks", task["id"], status="queued", attempt=task["attempt"] - 1, worker=None)
        else:
            patch("tasks", task["id"], status="cancelled")
        LOG.info("stopped %s", task["id"])
    except Exception as e:
        LOG.exception("task %s failed", task["id"]); PL.fail(task, worker, e)
    finally:
        done.set(); shutil.rmtree(work, ignore_errors=True)
        if task["pool"] == "render":
            m = (time.time() - t) / 60; k = "render-" + time.strftime("%Y-%m-%d"); db().update("usage", k, lambda d: {**(d or {"id": k}), "minutes": round((d or {}).get("minutes", 0) + m, 2)})
    return True


def main():
    a = argparse.ArgumentParser(); a.add_argument("--drain", action="store_true", help="exit when the queue is empty (batch / Cloud Run job)"); a.add_argument("--idle-exit", type=int, default=0, help="exit after this many idle seconds"); o = a.parse_args()
    logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}'); logging.getLogger("httpx").setLevel(logging.WARNING)
    name = f"{socket.gethostname()}-{os.getpid()}"; stop = threading.Event(); signal.signal(signal.SIGTERM, lambda *_: stop.set()); signal.signal(signal.SIGINT, lambda *_: stop.set())

    def presence():
        while not stop.is_set():
            db().put("workers", name, {"id": name, "seen": now(), "pools": list(settings().worker_pools), "device": os.environ.get("STUDIOVOICE_CYCLES_DEVICE", "CPU")}); stop.wait(20)
    threading.Thread(target=presence, daemon=True).start(); LOG.info("worker %s ready, pools %s", name, settings().worker_pools); idle = time.time()
    while not stop.is_set():
        if run_one(name, stop):
            idle = time.time(); continue
        if o.drain or (o.idle_exit and time.time() - idle > o.idle_exit):
            waiting = [t for t in db().query("tasks", status="queued") if t["pool"] in settings().worker_pools]
            if not waiting or over_budget():
                break
        stop.wait(2)
    db().delete("workers", name)


if __name__ == "__main__":
    main()
