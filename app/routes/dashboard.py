"""Dashboard page and aggregate API."""
from __future__ import annotations

from collections import Counter, defaultdict

from flask import Blueprint, jsonify, render_template
from sqlalchemy.orm import load_only

from ..constants import HR_SHORTLISTED, RECOMMENDATIONS, ST_DONE, ST_FAILED
from ..extensions import db
from ..models import Activity, Candidate, Job, User
from ..services.serializers import iso

bp = Blueprint("dashboard", __name__)


@bp.get("/")
def dashboard_page():
    return render_template("dashboard.html")


def _bucket(score: float) -> int:
    if score < 40:
        return 0
    if score < 60:
        return 1
    if score < 80:
        return 2
    return 3


@bp.get("/api/dashboard")
def dashboard_data():
    jobs = Job.query.order_by(Job.id).all()
    rows = (Candidate.query
            .options(load_only(Candidate.id, Candidate.job_id, Candidate.status, Candidate.ai_score,
                               Candidate.hr_score, Candidate.hr_status, Candidate.recommendation,
                               Candidate.analysis))
            .all())

    total = len(rows)
    done = [c for c in rows if c.status == ST_DONE]
    failed = sum(1 for c in rows if c.status == ST_FAILED)
    scores = [c.effective_score for c in done if c.effective_score is not None]

    buckets: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    recs = {r: 0 for r in RECOMMENDATIONS}
    missing: Counter = Counter()
    display: dict[str, str] = {}
    for c in done:
        if c.effective_score is not None:
            buckets[c.job_id][_bucket(c.effective_score)] += 1
        if c.recommendation in recs:
            recs[c.recommendation] += 1
        seen = set()
        skills = (c.analysis or {}).get("missing_required_skills") if isinstance(c.analysis, dict) else None
        for s in skills or []:
            key = str(s).strip().casefold()
            if key and key not in seen:
                seen.add(key)
                display.setdefault(key, str(s).strip())
                missing[key] += 1

    distribution = [{"job_id": j.id, "job_title": j.title, "buckets": buckets[j.id]}
                    for j in reversed(jobs) if j.id in buckets]

    act_rows = (db.session.query(Activity, User.username)
                .outerjoin(User, Activity.user_id == User.id)
                .order_by(Activity.created_at.desc(), Activity.id.desc()).limit(20).all())
    activity = [{"id": a.id, "action": a.action, "params": a.params or {}, "created_at": iso(a.created_at),
                 "user": username} for a, username in act_rows]

    return jsonify(
        totals={
            "jobs": len(jobs),
            "active_jobs": sum(1 for j in jobs if j.status == "active"),
            "cvs_total": total,
            "cvs_processed": len(done),
            "cvs_queue": total - len(done) - failed,
            "cvs_failed": failed,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "shortlisted": sum(1 for c in rows if c.hr_status == HR_SHORTLISTED),
        },
        score_distribution=distribution,
        recommendations=recs,
        missing_skills=[{"skill": display[k], "count": n} for k, n in missing.most_common(10)],
        activity=activity)
