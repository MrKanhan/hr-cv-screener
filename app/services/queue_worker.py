"""Thread-based processing queue (no Redis): queued -> extracting -> analyzing -> done | failed.

* One CV at a time by default (`max_workers` setting, 1-8 threads, read when the worker starts).
* Each job runs in its own app context; db.session.remove() afterwards.
* raw_text is stored after extraction, so re-analysis never repeats OCR (unless force_ocr).
* On start, rows stuck in extracting/analyzing (e.g. after a crash) go back to queued and every queued row is
  enqueued. An exception never kills a worker thread.
"""
from __future__ import annotations

import logging
import queue
import threading
import time

from flask import Flask, current_app, has_app_context

from ..constants import ST_ANALYZING, ST_DONE, ST_EXTRACTING, ST_FAILED, ST_QUEUED
from ..extensions import db
from ..models import Candidate, log_activity

log = logging.getLogger(__name__)

_WORKER: "QueueWorker | None" = None


def _short(e: BaseException, limit: int = 500) -> str:
    msg = str(e).strip() or type(e).__name__
    return msg[:limit]


# --------------------------------------------------------------------------------------------- one job
def process_candidate(candidate_id: int, force_ocr: bool = False) -> None:
    """Run the pipeline for one candidate (inside an app context). Never raises for pipeline errors: they are
    stored on the row (status=failed, error, attempts += 1)."""
    from . import settings_store
    from .analyzer import analyze_candidate, candidate_file_path

    c = db.session.get(Candidate, candidate_id)
    if c is None:
        log.info("candidate %s no longer exists - skipped", candidate_id)
        return
    if c.status != ST_QUEUED:
        log.info("candidate %s has status %s (not queued) - skipped", candidate_id, c.status)
        return
    try:
        c.status, c.progress, c.error = ST_EXTRACTING, 10, None
        db.session.commit()

        if force_ocr or not (c.raw_text or "").strip():
            from app.services.extraction import extract_text
            path = candidate_file_path(c)
            if not path.is_file():
                raise FileNotFoundError("the uploaded file is missing on disk")
            try:
                threshold = float(settings_store.get("ocr_conf_threshold") or 60)
            except (TypeError, ValueError):
                threshold = 60.0
            res = extract_text(str(path), ocr_langs=settings_store.get("ocr_langs") or "eng+ara+ckb",
                               vision_conf_threshold=threshold)
            c.raw_text = res.text or ""
            meta = res.to_meta() if hasattr(res, "to_meta") else {}
            c.ocr_meta = dict(meta or {})
        c.progress = 40
        db.session.commit()

        c.status, c.progress = ST_ANALYZING, 70
        db.session.commit()
        analyze_candidate(candidate_id)

        c = db.session.get(Candidate, candidate_id)
        c.status, c.progress, c.error = ST_DONE, 100, None
        log_activity("cv_done", "candidate", c.id, name=c.full_name or c.original_name,
                     job=c.job.title if c.job else "", score=c.ai_score)
        db.session.commit()
    except Exception as e:
        log.warning("candidate %s failed: %s", candidate_id, _short(e, 300))
        _mark_failed(candidate_id, e)


def _mark_failed(candidate_id: int, exc: BaseException) -> None:
    try:
        db.session.rollback()
        c = db.session.get(Candidate, candidate_id)
        if c is None:
            return
        c.status = ST_FAILED
        c.progress = 100
        c.error = _short(exc)
        c.attempts = (c.attempts or 0) + 1
        log_activity("cv_failed", "candidate", c.id, name=c.full_name or c.original_name,
                     job=c.job.title if c.job else "", error=_short(exc, 200))
        db.session.commit()
    except Exception:
        log.exception("could not mark candidate %s as failed", candidate_id)
        db.session.rollback()


# --------------------------------------------------------------------------------------------- worker
class QueueWorker:
    def __init__(self, app: Flask):
        self.app = app
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._pending: set[int] = set()
        self._running: set[int] = set()
        self._force: set[int] = set()
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()

    # --- lifecycle ---------------------------------------------------------------------------------------
    def start(self) -> None:
        if any(t.is_alive() for t in self._threads):
            return
        self._stop.clear()
        with self.app.app_context():
            from . import settings_store
            try:
                n = int(settings_store.get("max_workers") or 1)
            except (TypeError, ValueError):
                n = 1
            db.session.remove()
        n = max(1, min(8, n))
        self._threads = []
        for i in range(n):
            t = threading.Thread(target=self._loop, name=f"cv-worker-{i + 1}", daemon=True)
            t.start()
            self._threads.append(t)
        self.requeue_stuck()
        log.info("queue worker started with %d thread(s)", n)

    def stop(self, timeout: float = 5.0) -> None:
        global _WORKER
        if _WORKER is self:
            _WORKER = None
        self._stop.set()
        for _ in self._threads:
            self._q.put(None)
        for t in self._threads:
            t.join(timeout)
        self._threads = []
        # drop unconsumed stop sentinels but keep pending ids for a later start()
        keep = []
        while True:
            try:
                item = self._q.get_nowait()
            except queue.Empty:
                break
            self._q.task_done()
            if item is not None:
                keep.append(item)
        for item in keep:
            self._q.put(item)

    # --- queue -------------------------------------------------------------------------------------------
    def enqueue(self, candidate_id: int, force_ocr: bool = False) -> None:
        """Add a candidate id; no-op when it is already pending."""
        cid = int(candidate_id)
        with self._lock:
            if force_ocr:
                self._force.add(cid)
            if cid in self._pending:
                return
            self._pending.add(cid)
        self._q.put(cid)

    def enqueue_many(self, ids) -> None:
        for cid in ids:
            self.enqueue(cid)

    def requeue_stuck(self) -> None:
        """extracting/analyzing -> queued (interrupted runs), then enqueue every queued row (oldest first)."""
        with self.app.app_context():
            try:
                stuck = Candidate.query.filter(Candidate.status.in_((ST_EXTRACTING, ST_ANALYZING))).all()
                for c in stuck:
                    c.status, c.progress = ST_QUEUED, 0
                if stuck:
                    db.session.commit()
                    log.info("re-queued %d interrupted candidate(s)", len(stuck))
                ids = [cid for (cid,) in db.session.query(Candidate.id)
                       .filter(Candidate.status == ST_QUEUED).order_by(Candidate.id).all()]
            except Exception:
                log.exception("requeue_stuck failed")
                db.session.rollback()
                ids = []
            finally:
                db.session.remove()
        self.enqueue_many(ids)

    def stats(self) -> dict:
        with self._lock:
            return {"pending": len(self._pending), "running": len(self._running),
                    "workers": sum(1 for t in self._threads if t.is_alive())}

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Block until every enqueued item is processed (tests / CLI). True when idle."""
        end = time.monotonic() + timeout
        with self._q.all_tasks_done:
            while self._q.unfinished_tasks:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._q.all_tasks_done.wait(left)
        return True

    # --- thread body -------------------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                cid = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if cid is None:
                self._q.task_done()
                break
            with self._lock:
                self._pending.discard(cid)
                self._running.add(cid)
                force = cid in self._force
                self._force.discard(cid)
            try:
                with self.app.app_context():
                    try:
                        process_candidate(cid, force_ocr=force)
                    finally:
                        db.session.remove()
            except BaseException:  # never let anything kill the worker thread
                log.exception("unexpected error while processing candidate %s", cid)
            finally:
                with self._lock:
                    self._running.discard(cid)
                self._q.task_done()


def init_worker(app: Flask) -> QueueWorker:
    """Create (once) and start the worker; stored in app.extensions['queue_worker']."""
    global _WORKER
    w = app.extensions.get("queue_worker")
    if w is None:
        w = QueueWorker(app)
        app.extensions["queue_worker"] = w
    _WORKER = w
    w.start()
    return w


def get_worker() -> QueueWorker | None:
    """The current app's worker (None when it has none, e.g. tests); the module singleton only outside an
    app context."""
    if has_app_context():
        return current_app.extensions.get("queue_worker")
    return _WORKER
