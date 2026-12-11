from __future__ import annotations

from app.extensions import db
from app.models import Activity, Job, User, log_activity
from app.routes import dashboard as dash_routes
from tests.helpers_routes import mk_candidate


def test_dashboard_page(app, admin_client, monkeypatch):
    monkeypatch.setattr(dash_routes, "render_template", lambda name, **ctx: f"tpl:{name}")
    r = admin_client.get("/")
    assert r.status_code == 200 and r.data == b"tpl:dashboard.html"


def test_dashboard_requires_login(client):
    assert client.get("/api/dashboard").status_code == 401


def test_dashboard_empty(admin_client):
    d = admin_client.get("/api/dashboard").get_json()
    assert d["totals"] == {"jobs": 0, "active_jobs": 0, "cvs_total": 0, "cvs_processed": 0, "cvs_queue": 0,
                           "cvs_failed": 0, "avg_score": None, "shortlisted": 0}
    assert d["score_distribution"] == [] and d["missing_skills"] == [] and d["activity"] == []
    assert d["recommendations"] == {"strong_hire": 0, "interview": 0, "maybe": 0, "reject": 0}


def test_dashboard_numbers(app, admin_client, sample_job):
    j2 = Job(title="Second", status="archived")
    db.session.add(j2)
    db.session.commit()
    j1 = sample_job
    # effective scores: 95 (hr), 80, 79.9, 60, 59, 40, 39 ; job 2: 10
    mk_candidate(j1, "A", ai=50, hr=95, rec="strong_hire", missing=["SQL", "docker"], hr_status="shortlisted")
    mk_candidate(j1, "B", ai=80, rec="strong_hire", missing=["sql"])
    mk_candidate(j1, "C", ai=79.9, rec="interview", missing=["Docker", "docker"])
    mk_candidate(j1, "D", ai=60, rec="interview", missing=["Kubernetes"], hr_status="shortlisted")
    mk_candidate(j1, "E", ai=59, rec="maybe", missing=[])
    mk_candidate(j1, "F", ai=90, hr=40, rec="maybe", missing=["SQL"])
    mk_candidate(j1, "G", ai=39, rec="reject", missing=["SQL"])
    mk_candidate(j2, "H", ai=10, rec="reject", missing=["SQL"])
    mk_candidate(j1, "Q1", status="queued")
    mk_candidate(j1, "Q2", status="extracting")
    mk_candidate(j1, "X", status="failed")

    d = admin_client.get("/api/dashboard").get_json()
    t = d["totals"]
    assert (t["jobs"], t["active_jobs"]) == (2, 1)
    assert (t["cvs_total"], t["cvs_processed"], t["cvs_queue"], t["cvs_failed"]) == (11, 8, 2, 1)
    assert t["shortlisted"] == 2
    assert t["avg_score"] == round((95 + 80 + 79.9 + 60 + 59 + 40 + 39 + 10) / 8, 1)

    dist = {x["job_id"]: x for x in d["score_distribution"]}
    assert dist[j1.id]["job_title"] == "Python Developer"
    assert dist[j1.id]["buckets"] == [1, 2, 2, 2]       # <40: G | 40-59: E,F(hr 40) | 60-79: C,D | 80+: A(hr 95),B
    assert dist[j2.id]["buckets"] == [1, 0, 0, 0]
    assert d["recommendations"] == {"strong_hire": 2, "interview": 2, "maybe": 2, "reject": 2}
    ms = {m["skill"].lower(): m["count"] for m in d["missing_skills"]}
    assert ms == {"sql": 5, "docker": 2, "kubernetes": 1}
    assert d["missing_skills"][0]["count"] == 5 and len(d["missing_skills"]) <= 10


def test_dashboard_missing_skills_top_10(admin_client, sample_job):
    skills = [f"skill{i:02d}" for i in range(14)]
    for i, s in enumerate(skills):
        for k in range(14 - i):
            mk_candidate(sample_job, f"c{i}-{k}", ai=50, missing=[s])
    ms = admin_client.get("/api/dashboard").get_json()["missing_skills"]
    assert len(ms) == 10 and ms[0] == {"skill": "skill00", "count": 14}
    assert [m["count"] for m in ms] == sorted((m["count"] for m in ms), reverse=True)


def test_dashboard_activity_latest_20_with_username(app, admin_client):
    for i in range(25):
        log_activity("job_created", "job", i, 1, job=f"J{i}")
    log_activity("cv_uploaded", "candidate", 1, None, name="n")
    db.session.commit()
    acts = admin_client.get("/api/dashboard").get_json()["activity"]
    assert len(acts) == 20
    assert acts[0]["action"] == "cv_uploaded" and acts[0]["user"] is None
    assert acts[1]["user"] == "admin" and acts[1]["params"] == {"job": "J24"}
    assert set(acts[0]) == {"id", "action", "params", "created_at", "user"}
    assert acts[0]["id"] > acts[1]["id"]
