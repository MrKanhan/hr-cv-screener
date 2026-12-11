"""JSON shapes shared by the routes and the exporters (see docs/API.md)."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import defer

from ..constants import (
    HR_STATUSES, RECOMMENDATIONS, ST_DONE, ST_EXTRACTING, ST_ANALYZING, ST_FAILED, ST_QUEUED,
)
from ..extensions import db
from ..models import Candidate, Job

SEVERITY_NAMES = {0: "none", 1: "low", 2: "medium", 3: "high"}


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None


def rnd(v) -> float | None:
    return None if v is None else round(float(v), 1)


def effective_expr():
    """SQL expression for the effective score (HR score wins over the AI score)."""
    return func.coalesce(Candidate.hr_score, Candidate.ai_score)


# --------------------------------------------------------------------------- jobs
def job_dict(job: Job, with_counts: bool = False, _stats: dict | None = None) -> dict:
    d = {
        "id": job.id,
        "title": job.title,
        "department": job.department or "",
        "location": job.location or "",
        "employment_type": job.employment_type or "full_time",
        "required_years": float(job.required_years or 0),
        "required_skills": list(job.required_skills or []),
        "nice_skills": list(job.nice_skills or []),
        "education_req": job.education_req or "any",
        "languages_req": list(job.languages_req or []),
        "description": job.description or "",
        "weights": job.effective_weights(),
        "status": job.status,
        "created_at": iso(job.created_at),
        "updated_at": iso(job.updated_at),
    }
    if with_counts:
        d.update(job_counts([job.id], _stats).get(job.id) or _empty_counts())
    return d


def _empty_counts() -> dict:
    return {"candidate_count": 0, "done_count": 0, "queued_count": 0, "failed_count": 0,
            "avg_score": None, "top_score": None}


def job_counts(job_ids: list[int], _stats: dict | None = None) -> dict[int, dict]:
    """candidate/done/queued/failed counts + avg/top effective score for several jobs in ONE query."""
    out: dict[int, dict] = {jid: _empty_counts() for jid in job_ids}
    if not job_ids:
        return out
    rows = (db.session.query(Candidate.job_id, Candidate.status, Candidate.ai_score, Candidate.hr_score)
            .filter(Candidate.job_id.in_(job_ids)).all())
    scores: dict[int, list[float]] = defaultdict(list)
    for job_id, status, ai, hr in rows:
        c = out[job_id]
        c["candidate_count"] += 1
        if status == ST_DONE:
            c["done_count"] += 1
            eff = hr if hr is not None else ai
            if eff is not None:
                scores[job_id].append(eff)
        elif status == ST_FAILED:
            c["failed_count"] += 1
        else:
            c["queued_count"] += 1       # queued + extracting + analyzing = still in the pipeline
    for jid, vals in scores.items():
        out[jid]["avg_score"] = round(sum(vals) / len(vals), 1)
        out[jid]["top_score"] = round(max(vals), 1)
    return out


def status_counts(job_id: int) -> dict:
    rows = (db.session.query(Candidate.status, func.count(Candidate.id))
            .filter(Candidate.job_id == job_id).group_by(Candidate.status).all())
    counts = {s: 0 for s in (ST_QUEUED, ST_EXTRACTING, ST_ANALYZING, ST_DONE, ST_FAILED)}
    for s, n in rows:
        counts[s] = n
    counts["total"] = sum(counts.values())
    return counts


# --------------------------------------------------------------------------- candidates
def candidate_name(c: Candidate) -> str:
    return c.full_name or Path(c.original_name or "").stem or c.original_name or f"#{c.id}"


def _analysis(c: Candidate) -> dict:
    return c.analysis if isinstance(c.analysis, dict) else {}


def candidate_row(c: Candidate, rank: int | None) -> dict:
    a = _analysis(c)
    return {
        "id": c.id,
        "rank": rank,
        "name": candidate_name(c),
        "original_name": c.original_name,
        "email": c.email or "",
        "current_title": c.current_title or "",
        "total_years": c.total_years,
        "cv_language": c.cv_language,
        "ai_score": rnd(c.ai_score),
        "hr_score": rnd(c.hr_score),
        "score": rnd(c.effective_score),
        "recommendation": c.recommendation,
        "confidence": rnd(c.confidence),
        "red_flag_count": c.red_flag_count or 0,
        "max_severity": SEVERITY_NAMES.get(c.max_severity or 0, "none"),
        "missing_required_count": c.missing_required_count or 0,
        "matched_skills": list(a.get("matched_skills") or []),
        "missing_skills": list(a.get("missing_required_skills") or []),
        "hr_status": c.hr_status,
        "provider": c.provider,
        "model": c.model_used,
    }


def rank_info(c: Candidate) -> tuple[int | None, int]:
    """(rank among the job's done candidates or None if c is not done, number of done candidates)."""
    eff = effective_expr()
    base = db.session.query(func.count(Candidate.id)).filter(
        Candidate.job_id == c.job_id, Candidate.status == ST_DONE)
    total = base.scalar() or 0
    if c.status != ST_DONE or c.effective_score is None:
        return None, total
    mine = c.effective_score
    ahead = base.filter((eff > mine) | ((eff == mine) & (Candidate.id < c.id))).scalar() or 0
    return ahead + 1, total


def candidate_detail(c: Candidate) -> dict:
    rank, total_done = rank_info(c)
    job = c.job
    return {
        "id": c.id,
        "job": ({"id": job.id, "title": job.title, "required_skills": list(job.required_skills or []),
                 "nice_skills": list(job.nice_skills or []), "weights": job.effective_weights()}
                if job else None),
        "original_name": c.original_name,
        "name": candidate_name(c),
        "file_type": c.file_type,
        "mime": c.mime,
        "size_bytes": c.size_bytes,
        "status": c.status,
        "progress": c.progress or 0,
        "error": c.error,
        "attempts": c.attempts or 0,
        "created_at": iso(c.created_at),
        "analyzed_at": iso(c.analyzed_at),
        "provider": c.provider,
        "model_used": c.model_used,
        "analysis_lang": c.analysis_lang,
        "ocr_meta": c.ocr_meta,
        "hr_status": c.hr_status,
        "hr_score": rnd(c.hr_score),
        "hr_score_reason": c.hr_score_reason,
        "notes": c.notes or "",
        "ai_score": rnd(c.ai_score),
        "score": rnd(c.effective_score),
        "analysis": c.analysis if isinstance(c.analysis, dict) else None,
        "rank": rank,
        "total_done": total_done,
    }


def candidate_compare_item(c: Candidate) -> dict:
    a = _analysis(c)
    cand = a.get("candidate") or {}
    return {
        "id": c.id,
        "name": candidate_name(c),
        "score": rnd(c.effective_score),
        "ai_score": rnd(c.ai_score),
        "hr_score": rnd(c.hr_score),
        "sub_scores": a.get("sub_scores") or {},
        "matched_skills": list(a.get("matched_skills") or []),
        "missing_required_skills": list(a.get("missing_required_skills") or []),
        "strengths": list(a.get("strengths") or []),
        "weaknesses": list(a.get("weaknesses") or []),
        "red_flags": list(a.get("red_flags") or []),
        "mistake_count": c.mistake_count or 0,
        "recommendation": c.recommendation,
        "total_years": c.total_years if c.total_years is not None else cand.get("total_years_experience"),
        "current_title": c.current_title or cand.get("current_title") or "",
        "job_title": c.job.title if c.job else None,
    }


# --------------------------------------------------------------------------- leaderboard
def parse_leaderboard_filters(args) -> dict:
    """Validate the query-string filters shared by the leaderboard and the exports. Raises ValueError."""
    f: dict = {}
    raw = (args.get("min_score") or "").strip()
    if raw:
        try:
            f["min_score"] = float(raw)
        except ValueError as exc:
            raise ValueError("min_score must be a number") from exc
    rec = (args.get("recommendation") or "").strip()
    if rec:
        if rec not in RECOMMENDATIONS:
            raise ValueError("invalid recommendation")
        f["recommendation"] = rec
    hrs = (args.get("hr_status") or "").strip()
    if hrs:
        if hrs not in HR_STATUSES:
            raise ValueError("invalid hr_status")
        f["hr_status"] = hrs
    f["high_flags"] = (args.get("high_flags") or "").strip().lower() in ("1", "true", "yes", "on")
    f["skill"] = (args.get("skill") or "").strip()
    f["q"] = (args.get("q") or "").strip()
    return f


def leaderboard_rows(job_id: int, filters: dict | None = None) -> list[dict]:
    """Rows of the job's done candidates, best first. `rank` is the absolute position among ALL done
    candidates of the job (it does not change when filters hide rows)."""
    f = filters or {}
    cands = (Candidate.query.options(defer(Candidate.raw_text), defer(Candidate.features))
             .filter(Candidate.job_id == job_id, Candidate.status == ST_DONE).all())
    cands.sort(key=lambda c: (-(c.effective_score if c.effective_score is not None else -1.0), c.id))
    min_score = f.get("min_score")
    skill = (f.get("skill") or "").casefold()
    q = (f.get("q") or "").casefold()
    rows = []
    for rank, c in enumerate(cands, start=1):
        eff = c.effective_score
        if f.get("recommendation") and c.recommendation != f["recommendation"]:
            continue
        if f.get("hr_status") and c.hr_status != f["hr_status"]:
            continue
        if f.get("high_flags") and (c.max_severity or 0) < 3:
            continue
        if min_score is not None and (eff is None or eff < min_score):
            continue
        if skill and not any(skill in str(s).casefold() for s in (_analysis(c).get("matched_skills") or [])):
            continue
        if q and not any(q in str(v or "").casefold() for v in (c.full_name, c.email, c.original_name)):
            continue
        rows.append(candidate_row(c, rank))
    return rows
