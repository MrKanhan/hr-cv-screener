from __future__ import annotations

import io
import re
import sys
import types
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Activity, Candidate, Job
from app.routes import jobs as jobs_routes
from app.services import settings_store
from tests.helpers_routes import make_pdf, mk_candidate, pdf_upload

VALID = {"title": "Data Analyst", "department": "BI", "location": "Duhok", "employment_type": "contract",
         "required_years": 2, "required_skills": ["SQL", " Excel ", "sql"], "nice_skills": ["Power BI"],
         "education_req": "bachelor", "languages_req": ["English", "Arabic"], "description": "Analyse data",
         "weights": {"skills": 30, "experience": 30, "education": 10, "languages": 10, "cv_quality": 20}}


def upload_dir(app, job_id) -> Path:
    return Path(app.config["UPLOAD_DIR"]) / str(job_id)


@pytest.fixture()
def fake_worker(monkeypatch):
    """Inject a fake queue_worker module recording enqueued ids."""
    calls: list[int] = []
    mod = types.ModuleType("app.services.queue_worker")
    worker = types.SimpleNamespace(enqueue_many=lambda ids: calls.extend(ids), stats=lambda: {"pending": len(calls)})
    mod.get_worker = lambda: worker
    monkeypatch.setitem(sys.modules, "app.services.queue_worker", mod)
    return calls


# --------------------------------------------------------------------------- pages
def test_page_routes_pass_ids(app, admin_client, sample_job, monkeypatch):
    seen = {}
    monkeypatch.setattr(jobs_routes, "render_template", lambda name, **ctx: seen.update(name=name, ctx=ctx) or "ok")
    assert admin_client.get("/jobs").status_code == 200 and seen["name"] == "jobs/list.html"
    assert admin_client.get("/jobs/new").status_code == 200
    assert seen["name"] == "jobs/form.html" and seen["ctx"] == {"job_id": None}
    assert admin_client.get(f"/jobs/{sample_job.id}/edit").status_code == 200 and seen["ctx"] == {"job_id": sample_job.id}
    assert admin_client.get(f"/jobs/{sample_job.id}").status_code == 200
    assert seen["name"] == "jobs/detail.html" and seen["ctx"] == {"job_id": sample_job.id}
    assert admin_client.get("/jobs/999").status_code == 404
    assert admin_client.get("/jobs/999/edit").status_code == 404
    r = admin_client.get(f"/jobs/{sample_job.id}/compare?ids=3,1,3,2")
    assert r.status_code == 200 and seen["name"] == "candidates/compare.html"
    assert seen["ctx"] == {"job_id": sample_job.id, "ids": [3, 1, 2]}
    r = admin_client.get(f"/jobs/{sample_job.id}/compare?ids=1")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/jobs/{sample_job.id}")


# --------------------------------------------------------------------------- CRUD
def test_job_crud(app, admin_client):
    r = admin_client.post("/api/jobs", json=VALID)
    assert r.status_code == 201
    job = r.get_json()
    assert job["required_skills"] == ["SQL", "Excel"]          # trimmed + case-insensitive unique
    assert job["status"] == "active" and job["weights"]["skills"] == 30
    jid = job["id"]

    got = admin_client.get(f"/api/jobs/{jid}").get_json()
    assert got["title"] == "Data Analyst" and got["counts"]["total"] == 0

    r = admin_client.put(f"/api/jobs/{jid}", json={"title": "Senior Analyst", "required_skills": "SQL, Tableau\nR"})
    assert r.status_code == 200
    assert r.get_json()["title"] == "Senior Analyst" and r.get_json()["required_skills"] == ["SQL", "Tableau", "R"]
    assert r.get_json()["weights"] == VALID["weights"]          # untouched

    listing = admin_client.get("/api/jobs").get_json()
    assert listing[0]["id"] == jid and listing[0]["candidate_count"] == 0 and listing[0]["avg_score"] is None
    actions = [a.action for a in Activity.query.order_by(Activity.id)]
    assert actions == ["job_created", "job_updated"]

    assert admin_client.delete(f"/api/jobs/{jid}").status_code == 200
    assert admin_client.get(f"/api/jobs/{jid}").status_code == 404
    assert admin_client.put(f"/api/jobs/{jid}", json={"title": "x"}).status_code == 404


def test_job_defaults_and_validation(admin_client):
    r = admin_client.post("/api/jobs", json={"title": "Minimal"})
    assert r.status_code == 201 and r.get_json()["weights"] == {
        "skills": 40, "experience": 25, "education": 15, "languages": 10, "cv_quality": 10}
    assert admin_client.post("/api/jobs", json={"title": "  "}).status_code == 400
    assert admin_client.post("/api/jobs", json={}).status_code == 400
    assert admin_client.post("/api/jobs", json={"title": "x", "employment_type": "slave"}).status_code == 400
    assert admin_client.post("/api/jobs", json={"title": "x", "education_req": "kindergarten"}).status_code == 400
    assert admin_client.post("/api/jobs", json={"title": "x", "required_years": "lots"}).status_code == 400
    assert admin_client.post("/api/jobs", json={"title": "x", "required_skills": [{"a": 1}]}).status_code == 400
    assert Job.query.count() == 1


@pytest.mark.parametrize("weights", [
    {"skills": 40, "experience": 25, "education": 15, "languages": 10, "cv_quality": 11},   # sums to 101
    {"skills": 40, "experience": 25, "education": 15, "languages": 10},                      # missing key
    {"skills": 40.5, "experience": 24.5, "education": 15, "languages": 10, "cv_quality": 10},
    {"skills": "a", "experience": 25, "education": 15, "languages": 10, "cv_quality": 10},
    {"skills": 110, "experience": -10, "education": 0, "languages": 0, "cv_quality": 0},
    {"skills": 40, "experience": 25, "education": 15, "languages": 10, "cv_quality": 10, "bonus": 0},
    [40, 25, 15, 10, 10],
])
def test_weights_validation(admin_client, sample_job, weights):
    assert admin_client.post("/api/jobs", json={"title": "w", "weights": weights}).status_code == 400
    r = admin_client.put(f"/api/jobs/{sample_job.id}", json={"weights": weights})
    assert r.status_code == 400
    assert db.session.get(Job, sample_job.id).effective_weights()["skills"] == 40   # unchanged


def test_weights_accept_integral_floats(admin_client):
    w = {"skills": 50.0, "experience": 20, "education": 10, "languages": 10, "cv_quality": 10}
    r = admin_client.post("/api/jobs", json={"title": "w", "weights": w})
    assert r.status_code == 201 and r.get_json()["weights"]["skills"] == 50


def test_list_filters_and_counts(app, admin_client, sample_job):
    j2 = Job(title="Archived one", status="archived")
    db.session.add(j2)
    db.session.commit()
    mk_candidate(sample_job, "A", ai=80)
    mk_candidate(sample_job, "B", ai=60, hr=90)
    mk_candidate(sample_job, "Q", status="queued")
    mk_candidate(sample_job, "F", status="failed")
    ids = lambda q: [j["id"] for j in admin_client.get(f"/api/jobs?status={q}").get_json()]
    assert ids("active") == [sample_job.id] and ids("archived") == [j2.id] and set(ids("all")) == {sample_job.id, j2.id}
    assert admin_client.get("/api/jobs?status=bogus").status_code == 400
    j = admin_client.get("/api/jobs?status=active").get_json()[0]
    assert (j["candidate_count"], j["done_count"], j["queued_count"], j["failed_count"]) == (4, 2, 1, 1)
    assert j["top_score"] == 90.0 and j["avg_score"] == 85.0      # effective scores 80 and 90


def test_archive_and_unarchive(admin_client, sample_job):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/archive", json={"archived": True})
    assert r.get_json()["status"] == "archived"
    r = admin_client.post(f"/api/jobs/{sample_job.id}/archive", json={"archived": False})
    assert r.get_json()["status"] == "active"
    assert admin_client.post(f"/api/jobs/{sample_job.id}/archive", json={"archived": "yes"}).status_code == 400
    assert admin_client.post("/api/jobs/999/archive", json={}).status_code == 404
    assert "job_archived" in [a.action for a in Activity.query.all()]


# --------------------------------------------------------------------------- upload
def test_upload_valid_pdf(app, admin_client, sample_job, fake_worker):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data=pdf_upload("My CV.pdf"),
                          content_type="multipart/form-data")
    assert r.status_code == 201, r.data
    cand = r.get_json()["candidate"]
    assert cand["status"] == "queued" and cand["original_name"] == "My CV.pdf"
    c = db.session.get(Candidate, cand["id"])
    assert re.fullmatch(r"[0-9a-f]{32}\.pdf", c.stored_name)
    d = upload_dir(app, sample_job.id)
    assert (d / c.stored_name).is_file()
    assert [p.name for p in d.iterdir()] == [c.stored_name]       # no temp file left behind
    assert c.file_type == "pdf" and c.mime == "application/pdf" and len(c.file_hash) == 64 and c.size_bytes > 100
    assert fake_worker == [c.id]
    assert "cv_uploaded" in [a.action for a in Activity.query.all()]


def test_upload_works_without_worker(app, admin_client, sample_job, monkeypatch):
    mod = types.ModuleType("app.services.queue_worker")
    mod.get_worker = lambda: None
    monkeypatch.setitem(sys.modules, "app.services.queue_worker", mod)
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data=pdf_upload(), content_type="multipart/form-data")
    assert r.status_code == 201
    assert db.session.get(Candidate, r.get_json()["candidate"]["id"]).status == "queued"


def test_upload_client_filename_never_used_for_path(app, admin_client, sample_job):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data=pdf_upload("../../evil/../x.pdf"),
                          content_type="multipart/form-data")
    assert r.status_code == 201
    c = db.session.get(Candidate, r.get_json()["candidate"]["id"])
    assert c.original_name == "x.pdf"
    root = Path(app.config["UPLOAD_DIR"])
    assert {p.relative_to(root).parts[0] for p in root.rglob("*") if p.is_file()} == {str(sample_job.id)}


def test_upload_accepts_by_content_not_extension(app, admin_client, sample_job):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data=pdf_upload("resume.txt"),
                          content_type="multipart/form-data")
    assert r.status_code == 201
    assert db.session.get(Candidate, r.get_json()["candidate"]["id"]).file_type == "pdf"


def test_upload_spoofed_extension_rejected(app, admin_client, sample_job):
    fake = {"file": (io.BytesIO(b"MZ\x90\x00 this is an executable " * 20), "cv.pdf")}
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data=fake, content_type="multipart/form-data")
    assert r.status_code == 415 and r.get_json()["reason"] == "unsupported_type"
    assert Candidate.query.count() == 0
    d = upload_dir(app, sample_job.id)
    assert not d.exists() or not list(d.iterdir())


def test_upload_corrupt_pdf(app, admin_client, sample_job):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload",
                          data={"file": (io.BytesIO(b"%PDF-1.7 garbage that is not a pdf"), "a.pdf")},
                          content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["reason"] == "corrupt"


def test_upload_empty_and_missing_file(app, admin_client, sample_job):
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data={"file": (io.BytesIO(b""), "a.pdf")},
                          content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["reason"] == "empty"
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data={}, content_type="multipart/form-data")
    assert r.status_code == 400
    assert admin_client.post("/api/jobs/999/upload", data=pdf_upload(), content_type="multipart/form-data").status_code == 404


def test_upload_too_large(app, admin_client, sample_job):
    settings_store.set_one("max_file_mb", 1)
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data={"file": (io.BytesIO(big), "big.pdf")},
                          content_type="multipart/form-data")
    assert r.status_code == 413 and r.get_json()["reason"] == "too_large"
    d = upload_dir(app, sample_job.id)
    assert not d.exists() or not list(d.iterdir())
    assert Candidate.query.count() == 0


def test_upload_duplicate_per_job(app, admin_client, sample_job):
    data = make_pdf("same content")
    post = lambda jid: admin_client.post(f"/api/jobs/{jid}/upload", data={"file": (io.BytesIO(data), "a.pdf")},
                                          content_type="multipart/form-data")
    assert post(sample_job.id).status_code == 201
    r = post(sample_job.id)
    assert r.status_code == 409 and r.get_json()["reason"] == "duplicate"
    assert Candidate.query.count() == 1
    assert len(list(upload_dir(app, sample_job.id).iterdir())) == 1
    # the same file in ANOTHER job is fine
    other = Job(title="Other")
    db.session.add(other)
    db.session.commit()
    assert post(other.id).status_code == 201


# --------------------------------------------------------------------------- reanalyze / purge / delete
def test_reanalyze_all_and_only_failed(app, admin_client, sample_job, fake_worker):
    a = mk_candidate(sample_job, "A", raw_text="cv text a")
    b = mk_candidate(sample_job, "B", status="failed", raw_text="cv text b", error="boom")
    c = mk_candidate(sample_job, "C", status="queued")
    r = admin_client.post(f"/api/jobs/{sample_job.id}/reanalyze", json={"only_failed": True})
    assert r.get_json() == {"queued": 1} and fake_worker == [b.id]
    db.session.refresh(a); db.session.refresh(b)
    assert a.status == "done" and b.status == "queued" and b.error is None and b.raw_text == "cv text b"
    b.status = "failed"
    db.session.commit()
    fake_worker.clear()
    r = admin_client.post(f"/api/jobs/{sample_job.id}/reanalyze", json={})
    assert r.get_json() == {"queued": 2} and sorted(fake_worker) == sorted([a.id, b.id])
    db.session.refresh(a)
    assert a.status == "queued" and a.raw_text == "cv text a" and a.hr_status == "new"
    assert admin_client.post("/api/jobs/999/reanalyze", json={}).status_code == 404


def _real_candidate(app, admin_client, job, text):
    r = admin_client.post(f"/api/jobs/{job.id}/upload", data=pdf_upload(f"{text}.pdf", text),
                          content_type="multipart/form-data")
    assert r.status_code == 201
    return db.session.get(Candidate, r.get_json()["candidate"]["id"])


def test_purge_removes_candidates_and_files_keeps_job(app, admin_client, sample_job):
    c1 = _real_candidate(app, admin_client, sample_job, "one")
    c2 = _real_candidate(app, admin_client, sample_job, "two")
    d = upload_dir(app, sample_job.id)
    assert len(list(d.iterdir())) == 2
    r = admin_client.post(f"/api/jobs/{sample_job.id}/purge")
    assert r.get_json() == {"removed": 2}
    assert Candidate.query.count() == 0 and db.session.get(Job, sample_job.id) is not None
    assert not d.exists() or not list(d.iterdir())
    assert "job_purged" in [a.action for a in Activity.query.all()]


def test_delete_job_removes_files(app, admin_client, sample_job):
    _real_candidate(app, admin_client, sample_job, "one")
    d = upload_dir(app, sample_job.id)
    assert d.is_dir()
    assert admin_client.delete(f"/api/jobs/{sample_job.id}").status_code == 200
    assert not d.exists()
    assert Candidate.query.count() == 0 and db.session.get(Job, sample_job.id) is None
    assert "job_deleted" in [a.action for a in Activity.query.all()]


# --------------------------------------------------------------------------- leaderboard
@pytest.fixture()
def board(app, sample_job):
    j = sample_job
    return {
        "a": mk_candidate(j, "Alice Smith", ai=90, rec="strong_hire", matched=["Python", "Flask", "SQL"], missing=[], email="alice@corp.com"),
        "b": mk_candidate(j, "Bob Jones", ai=75, rec="interview", matched=["Python"], missing=["Flask", "SQL"], severity=3),
        "c": mk_candidate(j, "Carol", ai=60, hr=95, rec="maybe", matched=["SQL"], missing=["Python"], hr_status="shortlisted"),
        "d": mk_candidate(j, "Dave", ai=75, rec="interview", matched=["Docker"], missing=["Python"]),
        "q": mk_candidate(j, "Queued", status="queued"),
        "f": mk_candidate(j, "Failed", status="failed"),
    }


def lb(client, job, qs=""):
    r = client.get(f"/api/jobs/{job.id}/leaderboard{qs}")
    assert r.status_code == 200, r.data
    return r.get_json()


def test_leaderboard_sorted_by_effective_score_and_only_done(admin_client, sample_job, board):
    data = lb(admin_client, sample_job)
    assert data["total"] == 4
    assert [r["name"] for r in data["rows"]] == ["Carol", "Alice Smith", "Bob Jones", "Dave"]   # tie 75/75 -> id
    assert [r["rank"] for r in data["rows"]] == [1, 2, 3, 4]
    carol = data["rows"][0]
    assert carol["score"] == 95.0 and carol["ai_score"] == 60.0 and carol["hr_score"] == 95.0
    assert carol["hr_status"] == "shortlisted"
    bob = data["rows"][2]
    assert bob["max_severity"] == "high" and data["rows"][1]["max_severity"] == "none"
    assert bob["matched_skills"] == ["Python"] and bob["missing_skills"] == ["Flask", "SQL"]
    assert set(carol) == {"id", "rank", "name", "original_name", "email", "current_title", "total_years",
                          "cv_language", "ai_score", "hr_score", "score", "recommendation", "confidence",
                          "red_flag_count", "max_severity", "missing_required_count", "matched_skills",
                          "missing_skills", "hr_status", "provider", "model"}


def test_leaderboard_filters(admin_client, sample_job, board):
    names = lambda qs: [r["name"] for r in lb(admin_client, sample_job, qs)["rows"]]
    assert names("?min_score=80") == ["Carol", "Alice Smith"]               # effective score used
    assert names("?recommendation=interview") == ["Bob Jones", "Dave"]
    assert names("?high_flags=1") == ["Bob Jones"]
    assert names("?skill=sql") == ["Carol", "Alice Smith"]                  # case-insensitive substring
    assert names("?skill=pyth") == ["Alice Smith", "Bob Jones"]
    assert names("?q=ALICE") == ["Alice Smith"]
    assert names("?q=corp.com") == ["Alice Smith"]
    assert names("?q=bob jones.pdf") == ["Bob Jones"]                       # original_name matches too
    assert names("?hr_status=shortlisted") == ["Carol"]
    assert names("?min_score=80&skill=python") == ["Alice Smith"]
    assert names("?min_score=99") == []
    rows = lb(admin_client, sample_job, "?q=dave")["rows"]
    assert rows[0]["rank"] == 4                                              # absolute rank is kept
    for bad in ("?min_score=abc", "?recommendation=nope", "?hr_status=nope"):
        assert admin_client.get(f"/api/jobs/{sample_job.id}/leaderboard{bad}").status_code == 400
    assert admin_client.get("/api/jobs/999/leaderboard").status_code == 404


def test_status_endpoint(admin_client, sample_job, board, fake_worker):
    r = admin_client.get(f"/api/jobs/{sample_job.id}/status")
    assert r.status_code == 200
    data = r.get_json()
    assert data["queue"] == {"queued": 1, "extracting": 0, "analyzing": 0, "done": 4, "failed": 1, "total": 6}
    assert len(data["candidates"]) == 6
    q = next(c for c in data["candidates"] if c["name"] == "Queued")
    assert set(q) == {"id", "status", "progress", "error", "name"} and q["status"] == "queued"
    assert data["worker"] == {"pending": 0}
    assert admin_client.get("/api/jobs/999/status").status_code == 404


def test_status_endpoint_is_cheap(app, admin_client, sample_job, board):
    from sqlalchemy import event
    from app.extensions import db as _db
    n = {"q": 0}
    engine = _db.engine
    listener = lambda *a, **k: n.__setitem__("q", n["q"] + 1)
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert admin_client.get(f"/api/jobs/{sample_job.id}/status").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert n["q"] <= 6


def test_upload_above_request_ceiling_reports_too_large(app, admin_client, sample_job):
    app.config["MAX_CONTENT_LENGTH"] = 2048
    big = b"%PDF-1.4\n" + b"0" * 5000
    r = admin_client.post(f"/api/jobs/{sample_job.id}/upload", data={"file": (io.BytesIO(big), "big.pdf")},
                          content_type="multipart/form-data")
    assert r.status_code == 413 and r.get_json()["reason"] == "too_large"
