from __future__ import annotations

import sys
import types
from pathlib import Path

import pymupdf
import pytest

from app.extensions import db
from app.models import Activity, Candidate, Feedback, Job, TaskRun
from app.routes import candidates as cand_routes
from tests.helpers_routes import make_pdf, mk_candidate


@pytest.fixture()
def fake_worker(monkeypatch):
    calls: list[int] = []
    mod = types.ModuleType("app.services.queue_worker")
    mod.get_worker = lambda: types.SimpleNamespace(enqueue_many=lambda ids: calls.extend(ids), stats=lambda: {})
    monkeypatch.setitem(sys.modules, "app.services.queue_worker", mod)
    return calls


@pytest.fixture()
def stored(app, sample_job):
    """A done candidate with a real file on disk."""
    c = mk_candidate(sample_job, "Real File", ai=70, raw_text="cv text")
    d = Path(app.config["UPLOAD_DIR"]) / str(sample_job.id)
    d.mkdir(parents=True, exist_ok=True)
    (d / c.stored_name).write_bytes(make_pdf("stored cv"))
    return c


def actions():
    return [a.action for a in Activity.query.order_by(Activity.id)]


def test_candidate_page(app, admin_client, sample_job, monkeypatch):
    c = mk_candidate(sample_job, "P")
    seen = {}
    monkeypatch.setattr(cand_routes, "render_template", lambda name, **ctx: seen.update(name=name, ctx=ctx) or "ok")
    assert admin_client.get(f"/candidates/{c.id}").status_code == 200
    assert seen == {"name": "candidates/detail.html", "ctx": {"candidate_id": c.id}}
    assert admin_client.get("/candidates/999").status_code == 404


def test_detail_with_rank(admin_client, sample_job):
    mk_candidate(sample_job, "Top", ai=90)
    mid = mk_candidate(sample_job, "Mid", ai=60, hr=85, notes="hello")
    mk_candidate(sample_job, "Low", ai=40)
    mk_candidate(sample_job, "Queued", status="queued")
    d = admin_client.get(f"/api/candidates/{mid.id}").get_json()
    assert d["rank"] == 2 and d["total_done"] == 3
    assert d["ai_score"] == 60.0 and d["hr_score"] == 85.0 and d["score"] == 85.0 and d["notes"] == "hello"
    assert d["job"]["id"] == sample_job.id and d["job"]["required_skills"] == ["Python", "Flask", "SQL"]
    assert set(d["job"]) == {"id", "title", "required_skills", "nice_skills", "weights"}
    assert d["analysis"]["matched_skills"] == ["Python", "Flask"]
    for k in ("original_name", "file_type", "mime", "size_bytes", "status", "progress", "error", "attempts",
              "created_at", "analyzed_at", "provider", "model_used", "analysis_lang", "ocr_meta", "hr_status",
              "hr_score_reason"):
        assert k in d
    q = Candidate.query.filter_by(status="queued").first()
    dq = admin_client.get(f"/api/candidates/{q.id}").get_json()
    assert dq["rank"] is None and dq["analysis"] is None and dq["score"] is None
    assert admin_client.get("/api/candidates/999").status_code == 404


def test_file_inline_and_path_safe(app, admin_client, sample_job, stored):
    r = admin_client.get(f"/api/candidates/{stored.id}/file")
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert r.headers["Content-Disposition"].startswith("inline")
    assert r.data.startswith(b"%PDF")
    r.close()                                  # release the file handle (Windows cannot unlink open files)
    # missing on disk
    (Path(app.config["UPLOAD_DIR"]) / str(sample_job.id) / stored.stored_name).unlink()
    assert admin_client.get(f"/api/candidates/{stored.id}/file").status_code == 404
    # tampered stored_name must never escape uploads/
    secret = Path(app.config["UPLOAD_DIR"]).parent / "secret.pdf"
    secret.write_bytes(b"%PDF-secret")
    for evil in ("../../secret.pdf", "..\\..\\secret.pdf", str(secret), "/etc/passwd"):
        stored.stored_name = evil
        db.session.commit()
        assert admin_client.get(f"/api/candidates/{stored.id}/file").status_code == 404


def test_file_requires_login(app, client, stored):
    assert client.get(f"/api/candidates/{stored.id}/file").status_code == 401


def test_text_endpoint(admin_client, sample_job):
    c = mk_candidate(sample_job, "T", raw_text="line one\nسطر", ocr_meta={"method": "ocr"})
    d = admin_client.get(f"/api/candidates/{c.id}/text").get_json()
    assert d == {"text": "line one\nسطر", "ocr_meta": {"method": "ocr"}}


def test_retry_and_reanalyze(admin_client, sample_job, fake_worker):
    failed = mk_candidate(sample_job, "F", status="failed", error="no text")
    r = admin_client.post(f"/api/candidates/{failed.id}/retry")
    assert r.get_json() == {"status": "queued"} and fake_worker == [failed.id]
    db.session.refresh(failed)
    assert failed.status == "queued" and failed.error is None and failed.raw_text is None
    done = mk_candidate(sample_job, "D", raw_text="keep me")
    assert admin_client.post(f"/api/candidates/{done.id}/reanalyze").get_json() == {"status": "queued"}
    db.session.refresh(done)
    assert done.status == "queued" and done.raw_text == "keep me" and done.hr_status == "new"
    busy = mk_candidate(sample_job, "B", status="analyzing")
    assert admin_client.post(f"/api/candidates/{busy.id}/retry").status_code == 409
    assert admin_client.post("/api/candidates/999/retry").status_code == 404


def test_delete_removes_file_and_logs(app, admin_client, sample_job, stored):
    path = Path(app.config["UPLOAD_DIR"]) / str(sample_job.id) / stored.stored_name
    assert path.exists()
    cid = stored.id
    assert admin_client.delete(f"/api/candidates/{cid}").status_code == 200
    assert not path.exists() and db.session.get(Candidate, cid) is None
    assert "candidate_deleted" in actions()
    assert admin_client.delete(f"/api/candidates/{cid}").status_code == 404


@pytest.mark.parametrize("status,fb_type,target,action", [
    ("shortlisted", "shortlist", 78.0, "shortlisted"),
    ("rejected", "reject", 22.0, "rejected"),
    ("hired", "hire", 92.0, "hired"),
])
def test_hr_status_records_feedback(admin_client, sample_job, status, fb_type, target, action):
    c = mk_candidate(sample_job, "S", ai=70, raw_text="cv")
    r = admin_client.post(f"/api/candidates/{c.id}/status", json={"hr_status": status})
    assert r.status_code == 200 and r.get_json()["hr_status"] == status
    fb = Feedback.query.one()
    assert fb.type == fb_type and fb.target_score == target and fb.candidate_id == c.id
    assert fb.job_id == sample_job.id and fb.cv_text == "cv" and fb.job_snapshot["title"] == sample_job.title
    assert fb.created_by == 1
    assert action in actions()
    # repeating the same status is a no-op (no duplicate training example)
    admin_client.post(f"/api/candidates/{c.id}/status", json={"hr_status": status})
    assert Feedback.query.count() == 1


def test_hr_status_new_records_nothing_and_validates(admin_client, sample_job):
    c = mk_candidate(sample_job, "S", hr_status="shortlisted")
    r = admin_client.post(f"/api/candidates/{c.id}/status", json={"hr_status": "new"})
    assert r.get_json()["hr_status"] == "new" and Feedback.query.count() == 0
    assert admin_client.post(f"/api/candidates/{c.id}/status", json={"hr_status": "maybe"}).status_code == 400
    assert admin_client.post(f"/api/candidates/{c.id}/status", json={}).status_code == 400
    assert admin_client.post("/api/candidates/999/status", json={"hr_status": "hired"}).status_code == 404


def test_notes(admin_client, sample_job):
    c = mk_candidate(sample_job, "N")
    assert admin_client.post(f"/api/candidates/{c.id}/notes", json={"notes": "Call on Monday"}).status_code == 200
    db.session.refresh(c)
    assert c.notes == "Call on Monday"
    assert admin_client.post(f"/api/candidates/{c.id}/notes", json={"notes": 5}).status_code == 400
    assert admin_client.post(f"/api/candidates/{c.id}/notes", json={"notes": "x" * 10001}).status_code == 400
    assert admin_client.post(f"/api/candidates/{c.id}/notes", json={"notes": ""}).status_code == 200


def test_score_adjust_and_clear(admin_client, sample_job):
    c = mk_candidate(sample_job, "A", ai=62.5)
    r = admin_client.post(f"/api/candidates/{c.id}/score-adjust", json={"score": 88, "reason": "Great interview"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["hr_score"] == 88.0 and d["ai_score"] == 62.5 and d["score"] == 88.0
    assert d["hr_score_reason"] == "Great interview"
    fb = Feedback.query.one()
    assert fb.type == "score_adjust" and fb.target_score == 88.0
    assert fb.payload == {"score": 88.0, "reason": "Great interview"}
    assert "score_adjusted" in actions()
    r = admin_client.post(f"/api/candidates/{c.id}/score-adjust", json={"clear": True})
    d = r.get_json()
    assert d["hr_score"] is None and d["hr_score_reason"] is None and d["score"] == 62.5 and d["ai_score"] == 62.5
    assert Feedback.query.count() == 1


@pytest.mark.parametrize("body", [
    {"score": 80}, {"score": 80, "reason": ""}, {"score": 80, "reason": "   "},
    {"reason": "x"}, {"score": -1, "reason": "x"}, {"score": 101, "reason": "x"},
    {"score": "abc", "reason": "x"}, {"score": True, "reason": "x"}, {"score": None, "reason": "x"},
    {"score": float("nan"), "reason": "x"},
])
def test_score_adjust_validation(admin_client, sample_job, body):
    c = mk_candidate(sample_job, "A", ai=50)
    r = admin_client.post(f"/api/candidates/{c.id}/score-adjust", json=body)
    assert r.status_code == 400
    db.session.refresh(c)
    assert c.hr_score is None and Feedback.query.count() == 0


def test_feedback_flag_wrong_and_mistake_missed(admin_client, sample_job):
    c = mk_candidate(sample_job, "A", raw_text="cv")
    r = admin_client.post(f"/api/candidates/{c.id}/feedback", json={"type": "flag_wrong", "index": 0})
    assert r.status_code == 201
    fb = Feedback.query.filter_by(type="flag_wrong").one()
    assert fb.payload["index"] == 0 and fb.payload["flag"]["category"] == "date_overlap"
    assert fb.target_score is None
    r = admin_client.post(f"/api/candidates/{c.id}/feedback", json={"type": "mistake_missed", "detail": "typo in name"})
    assert r.status_code == 201
    assert Feedback.query.filter_by(type="mistake_missed").one().payload == {"detail": "typo in name"}
    bad = [{"type": "flag_wrong"}, {"type": "flag_wrong", "index": 5}, {"type": "flag_wrong", "index": -1},
           {"type": "flag_wrong", "index": "0"}, {"type": "mistake_missed"}, {"type": "mistake_missed", "detail": " "},
           {"type": "shortlist"}, {}]
    for body in bad:
        assert admin_client.post(f"/api/candidates/{c.id}/feedback", json=body).status_code == 400, body
    assert Feedback.query.count() == 2


@pytest.mark.parametrize("lang", ["en", "ar", "ckb"])
def test_report_pdf(admin_client, sample_job, lang):
    c = mk_candidate(sample_job, "Report Me", ai=77, notes="note")
    r = admin_client.get(f"/api/candidates/{c.id}/report.pdf?lang={lang}")
    assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data.startswith(b"%PDF")
    doc = pymupdf.open(stream=r.data, filetype="pdf")
    assert doc.page_count >= 1
    assert "Python" in doc[0].get_text()
    assert admin_client.get("/api/candidates/999/report.pdf").status_code == 404


def test_report_pdf_for_unanalysed_candidate(admin_client, sample_job):
    c = mk_candidate(sample_job, "Q", status="queued")
    r = admin_client.get(f"/api/candidates/{c.id}/report.pdf?lang=ckb")
    assert r.status_code == 200 and r.data.startswith(b"%PDF")


# --------------------------------------------------------------------------- compare / tasks
def test_compare(admin_client, sample_job):
    other = Job(title="Other job")
    db.session.add(other)
    db.session.commit()
    a = mk_candidate(sample_job, "A", ai=80)
    b = mk_candidate(other, "B", ai=55, hr=60)
    c = mk_candidate(sample_job, "C", ai=40)
    r = admin_client.get(f"/api/compare?ids={b.id},{a.id}")
    assert r.status_code == 200
    items = r.get_json()["candidates"]
    assert [i["id"] for i in items] == [b.id, a.id]
    assert items[0]["job_title"] == "Other job" and items[0]["score"] == 60.0 and items[0]["ai_score"] == 55.0
    assert set(items[1]) == {"id", "name", "score", "ai_score", "hr_score", "sub_scores", "matched_skills",
                             "missing_required_skills", "strengths", "weaknesses", "red_flags", "mistake_count",
                             "recommendation", "total_years", "current_title", "job_title"}
    assert items[1]["sub_scores"]["skills"] == 80 and items[1]["missing_required_skills"] == ["SQL"]
    assert admin_client.get(f"/api/compare?ids={a.id},{b.id},{c.id}").status_code == 200


def test_compare_validation(admin_client, sample_job):
    ids = [mk_candidate(sample_job, f"C{i}").id for i in range(5)]
    for q in ("", f"?ids={ids[0]}", f"?ids={ids[0]},{ids[0]}", "?ids=" + ",".join(map(str, ids)),
              "?ids=1,abc", "?ids=1,,"):
        assert admin_client.get(f"/api/compare{q}").status_code == 400, q
    assert admin_client.get(f"/api/compare?ids={ids[0]},999").status_code == 404


def test_task_status(admin_client):
    t = TaskRun(kind="retrain", status="done", progress=100, message="ok", result={"x": 1})
    db.session.add(t)
    db.session.commit()
    assert admin_client.get(f"/api/tasks/{t.id}").get_json() == {
        "id": t.id, "kind": "retrain", "status": "done", "progress": 100, "message": "ok", "result": {"x": 1}}
    assert admin_client.get("/api/tasks/999").status_code == 404
