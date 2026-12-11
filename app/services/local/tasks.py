"""Background tasks with progress (TaskRun rows) for retraining and the local-vs-cloud comparison.

Each task runs in a daemon thread with its own app context (or inline when app.config["LOCAL_MODEL_SYNC_TASKS"] is
true - used by tests, in-memory SQLite does not like a second thread)."""
from __future__ import annotations

import logging
import threading

from flask import current_app

from ...extensions import db
from ...models import TaskRun, utcnow

log = logging.getLogger(__name__)


def create(kind: str, user_id: int | None, message: str = "") -> TaskRun:
    t = TaskRun(kind=kind, status="running", progress=0, message=message[:300], created_by=user_id)
    db.session.add(t)
    db.session.commit()
    return t


def progress(task_id: int, pct: int, message: str) -> None:
    t = db.session.get(TaskRun, task_id)
    if t is None:
        return
    t.progress = int(max(0, min(100, pct)))
    t.message = (message or "")[:300]
    db.session.commit()


def finish(task_id: int, result: dict, message: str = "done") -> None:
    t = db.session.get(TaskRun, task_id)
    if t is None:
        return
    t.status, t.progress, t.message, t.result, t.finished_at = "done", 100, message[:300], result, utcnow()
    db.session.commit()


def fail(task_id: int, message: str) -> None:
    db.session.rollback()
    t = db.session.get(TaskRun, task_id)
    if t is None:
        return
    t.status, t.message, t.finished_at = "failed", (message or "failed")[:300], utcnow()
    db.session.commit()


def get(task_id: int) -> dict | None:
    t = db.session.get(TaskRun, task_id)
    if t is None:
        return None
    return {"id": t.id, "kind": t.kind, "status": t.status, "progress": t.progress or 0,
            "message": t.message or "", "result": t.result}


def launch(task_id: int, target, *args, on_exit=None) -> None:
    """Run target(task_id, *args) in a daemon thread with its own app context (inline in sync mode).
    Exceptions mark the task failed; on_exit() always runs afterwards."""
    app = current_app._get_current_object()

    def body():
        try:
            target(task_id, *args)
        except Exception as e:
            log.exception("background task %s failed", task_id)
            try:
                fail(task_id, str(e) or type(e).__name__)
            except Exception:  # pragma: no cover - DB gone
                log.exception("could not mark task %s as failed", task_id)
        finally:
            if on_exit:
                on_exit()

    if app.config.get("LOCAL_MODEL_SYNC_TASKS"):
        body()
        return

    def thread_main():
        with app.app_context():
            try:
                body()
            finally:
                db.session.remove()

    threading.Thread(target=thread_main, name=f"local-task-{task_id}", daemon=True).start()
