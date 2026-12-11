"""Queue worker: pipeline status transitions, no repeated OCR, failure path, requeue of stuck rows and the
threaded worker end-to-end (extraction and AI provider mocked)."""
from __future__ import annotations

import json

import pytest
import requests
from cryptography.fernet import Fernet

import app.services.extraction as extraction_pkg
from app import create_app
from app.extensions import db
from app.models import Activity, Candidate, Job
from app.services import queue_worker
from app.services.ai import base, registry
from app.services.ai.base import ChatResult, ProviderError
from app.services.queue_worker import QueueWorker, init_worker, process_candidate

CV_TEXT = "Jane Doe. Python developer at ACME 2019-2024. Skills: Python, Flask, SQL. BSc 2018."
REPLY = json.dumps({
    "candidate": {"full_name": "Jane Doe", "email": "jane@example.com"},
    "detected_cv_language": "en", "overall_score": 80,
    "sub_scores": {"skills": 90, "experience": 80, "education": 70, "languages": 60, "cv_quality": 50},
    "matched_skills": ["Python"], "missing_required_skills": [], "red_flags": [], "mistakes": [],
    "summary": "ok", "recommendation": "interview", "confidence": 70,
})


class FakeExtraction:
    def __init__(self, text):
        self.text = text

    def to_meta(self):
        return {"method": "text_layer", "page_count": 1, "confidence": None, "needs_vision": False, "warnings": []}


class FakeProvider:
    name, model, model_supports_vision = "openrouter", "fake/model:free", False

    def __init__(self, on_chat=None):
        self.on_chat = on_chat
        self.calls = 0

    def chat(self, messages, *, json_mode=True, images=None):
        self.calls += 1
        if self.on_chat:
            self.on_chat(messages)
        if "PLEASE-FAIL" in messages[1]["content"]:
            raise ProviderError("upstream exploded (HTTP 500)", status=500)
        return ChatResult(text=REPLY, model=self.model, usage={})


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-envtestkey-000000000000e1e1")
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())

    def blocked(*a, **k):
        raise AssertionError("unexpected real HTTP call")
    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr(base, "sleep", lambda s: None)


def add_candidate(app, job, name="cv.pdf", status="queued", raw_text=None, with_file=True) -> Candidate:
    stored = f"{abs(hash(name)):x}.pdf"
    if with_file:
        folder = app.config["UPLOAD_DIR"] / str(job.id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / stored).write_bytes(b"%PDF-1.4 fake")
    c = Candidate(job_id=job.id, original_name=name, stored_name=stored, file_hash=f"{abs(hash(name)):064x}"[:64],
                  file_type="pdf", status=status, raw_text=raw_text)
    db.session.add(c)
    db.session.commit()
    return c


def status_of(cid):
    return db.session.get(Candidate, cid).status


# --------------------------------------------------------------------------------------------- process_candidate
def test_process_candidate_end_to_end(app, sample_job, monkeypatch):
    c = add_candidate(app, sample_job, name="Jane CV.pdf")
    seen = {}

    def fake_extract(path, ocr_langs="", vision_conf_threshold=0.0):
        seen["extract_status"] = status_of(c.id)
        seen["extract_args"] = (path, ocr_langs, vision_conf_threshold)
        return FakeExtraction(CV_TEXT)
    monkeypatch.setattr(extraction_pkg, "extract_text", fake_extract, raising=False)
    fp = FakeProvider(on_chat=lambda m: seen.setdefault("chat_status", status_of(c.id)))
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [fp])

    process_candidate(c.id)
    db.session.expire_all()
    c = db.session.get(Candidate, c.id)
    assert seen["extract_status"] == "extracting" and seen["chat_status"] == "analyzing"
    path, langs, thr = seen["extract_args"]
    assert path.replace("\\", "/").endswith(f"{sample_job.id}/{c.stored_name}")
    assert langs == "eng+ara+ckb" and thr == 60.0
    assert c.status == "done" and c.progress == 100 and c.error is None
    assert c.raw_text == CV_TEXT and c.ocr_meta["method"] == "text_layer"
    assert c.full_name == "Jane Doe" and c.ai_score is not None and c.model_used == "fake/model:free"
    act = Activity.query.filter_by(action="cv_done").one()
    assert act.entity_id == c.id and act.params["name"] == "Jane Doe" and act.params["job"] == "Python Developer"
    assert act.params["score"] == c.ai_score


def test_reanalysis_does_not_repeat_ocr(app, sample_job, monkeypatch):
    c = add_candidate(app, sample_job, raw_text=CV_TEXT, with_file=False)
    monkeypatch.setattr(extraction_pkg, "extract_text",
                        lambda *a, **k: pytest.fail("OCR must not run again"), raising=False)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [FakeProvider()])
    process_candidate(c.id)
    assert status_of(c.id) == "done"


def test_force_ocr_extracts_again(app, sample_job, monkeypatch):
    c = add_candidate(app, sample_job, raw_text="old text " * 10)
    calls = []
    monkeypatch.setattr(extraction_pkg, "extract_text",
                        lambda *a, **k: calls.append(a) or FakeExtraction(CV_TEXT), raising=False)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [FakeProvider()])
    process_candidate(c.id, force_ocr=True)
    assert len(calls) == 1 and db.session.get(Candidate, c.id).raw_text == CV_TEXT


def test_failure_sets_error_and_attempts(app, sample_job, monkeypatch):
    c = add_candidate(app, sample_job, raw_text="PLEASE-FAIL " + CV_TEXT)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [FakeProvider()])
    process_candidate(c.id)
    db.session.expire_all()
    c = db.session.get(Candidate, c.id)
    assert c.status == "failed" and "upstream exploded" in c.error and c.attempts == 1
    assert Activity.query.filter_by(action="cv_failed", entity_id=c.id).count() == 1

    process_candidate(c.id)                      # not queued -> skipped
    assert db.session.get(Candidate, c.id).attempts == 1
    c.status = "queued"                          # retry = set queued + enqueue
    db.session.commit()
    process_candidate(c.id)
    assert db.session.get(Candidate, c.id).attempts == 2


def test_missing_file_and_extraction_errors_fail_cleanly(app, sample_job, monkeypatch):
    c1 = add_candidate(app, sample_job, name="gone.pdf", with_file=False)
    monkeypatch.setattr(extraction_pkg, "extract_text", lambda *a, **k: FakeExtraction(CV_TEXT), raising=False)
    process_candidate(c1.id)
    assert status_of(c1.id) == "failed" and "missing" in db.session.get(Candidate, c1.id).error

    c2 = add_candidate(app, sample_job, name="corrupt.pdf")

    def boom(*a, **k):
        raise ValueError("corrupt PDF")
    monkeypatch.setattr(extraction_pkg, "extract_text", boom, raising=False)
    process_candidate(c2.id)
    assert status_of(c2.id) == "failed" and db.session.get(Candidate, c2.id).error == "corrupt PDF"

    c3 = add_candidate(app, sample_job, name="empty.pdf")
    monkeypatch.setattr(extraction_pkg, "extract_text", lambda *a, **k: FakeExtraction(""), raising=False)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [FakeProvider()])
    process_candidate(c3.id)
    assert status_of(c3.id) == "failed" and "No readable text" in db.session.get(Candidate, c3.id).error


def test_requeue_stuck_and_enqueue_dedupe(app, sample_job):
    a = add_candidate(app, sample_job, name="a.pdf", status="extracting")
    b = add_candidate(app, sample_job, name="b.pdf", status="analyzing")
    q = add_candidate(app, sample_job, name="q.pdf", status="queued")
    d = add_candidate(app, sample_job, name="d.pdf", status="done")
    w = QueueWorker(app)                         # not started: nothing consumes the queue
    w.requeue_stuck()
    db.session.expire_all()
    assert [status_of(x.id) for x in (a, b, q, d)] == ["queued", "queued", "queued", "done"]
    assert w.stats() == {"pending": 3, "running": 0, "workers": 0}
    w.enqueue(a.id)
    w.enqueue_many([b.id, q.id])
    assert w.stats()["pending"] == 3
    w.enqueue(d.id)
    assert w.stats()["pending"] == 4


# --------------------------------------------------------------------------------------------- threaded worker
@pytest.fixture()
def file_app(tmp_path):
    """File-based SQLite so the worker thread gets its own connection (WAL)."""
    app = create_app({
        "TESTING": True, "START_WORKER": False, "WTF_CSRF_ENABLED": False,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "q.db").as_posix(),
        "UPLOAD_DIR": tmp_path / "uploads", "DATA_DIR": tmp_path / "data", "SERVER_NAME": "localhost",
    })
    with app.app_context():
        yield app
        w = app.extensions.get("queue_worker")
        if w:
            w.stop()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def test_worker_thread_processes_queue(file_app, monkeypatch):
    job = Job(title="Data Analyst", required_skills=["SQL"])
    db.session.add(job)
    db.session.commit()
    good = add_candidate(file_app, job, name="good.pdf")
    bad = add_candidate(file_app, job, name="bad.pdf", raw_text="PLEASE-FAIL " + CV_TEXT)
    late = add_candidate(file_app, job, name="late.pdf")
    monkeypatch.setattr(extraction_pkg, "extract_text", lambda *a, **k: FakeExtraction(CV_TEXT), raising=False)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [FakeProvider()])

    w = init_worker(file_app)                    # starts the thread and enqueues every queued row
    assert queue_worker.get_worker() is w and file_app.extensions["queue_worker"] is w
    assert w.wait_idle(30)
    db.session.expire_all()
    assert status_of(good.id) == "done" and status_of(late.id) == "done"
    assert status_of(bad.id) == "failed"         # the exception did not kill the thread
    assert w.stats() == {"pending": 0, "running": 0, "workers": 1}

    # retry: set queued + enqueue -> processed again by the same thread
    c = db.session.get(Candidate, bad.id)
    c.status, c.raw_text = "queued", CV_TEXT
    db.session.commit()
    w.enqueue(bad.id)
    assert w.wait_idle(30)
    db.session.expire_all()
    assert status_of(bad.id) == "done"
    w.stop()
    assert w.stats()["workers"] == 0

    # a restart after stop() works (no stale stop sentinels) and picks up queued rows
    again = add_candidate(file_app, job, name="again.pdf")
    w.start()
    assert w.wait_idle(30)
    db.session.expire_all()
    assert status_of(again.id) == "done" and w.stats()["workers"] == 1
