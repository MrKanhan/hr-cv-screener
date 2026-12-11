"""Jobs: pages, CRUD API, CV upload, queue status, leaderboard and exports."""
from __future__ import annotations

import logging

from flask import Blueprint, Response, jsonify, redirect, render_template, request
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge

from ..constants import (
    DEFAULT_WEIGHTS, EDUCATION_LEVELS, EMPLOYMENT_TYPES, SCORE_KEYS, ST_DONE, ST_FAILED, ST_QUEUED, UI_LANGS,
)
from ..extensions import db
from ..models import Candidate, Job, log_activity
from ..security import api_error
from ..services import export, serializers as ser, settings_store, storage

bp = Blueprint("jobs", __name__)
log = logging.getLogger(__name__)

_UPLOAD_STATUS = {"too_large": 413, "empty": 400, "unsupported_type": 415, "corrupt": 400, "duplicate": 409}


# --------------------------------------------------------------------------- pages
@bp.get("/jobs")
def jobs_page():
    return render_template("jobs/list.html")


@bp.get("/jobs/new")
def job_new_page():
    return render_template("jobs/form.html", job_id=None)


@bp.get("/jobs/<int:job_id>/edit")
def job_edit_page(job_id: int):
    if db.session.get(Job, job_id) is None:
        return api_error("job not found", 404)
    return render_template("jobs/form.html", job_id=job_id)


@bp.get("/jobs/<int:job_id>")
def job_detail_page(job_id: int):
    if db.session.get(Job, job_id) is None:
        return api_error("job not found", 404)
    return render_template("jobs/detail.html", job_id=job_id)


def parse_ids(raw: str | None) -> list[int] | None:
    """'1,2,3' -> [1, 2, 3] (unique, order kept). None when malformed."""
    out: list[int] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            return None
        n = int(part)
        if n not in out:
            out.append(n)
    return out


@bp.get("/jobs/<int:job_id>/compare")
def job_compare_page(job_id: int):
    if db.session.get(Job, job_id) is None:
        return api_error("job not found", 404)
    ids = parse_ids(request.args.get("ids"))
    if ids is None or not 2 <= len(ids) <= 4:
        return redirect(f"/jobs/{job_id}")
    return render_template("candidates/compare.html", job_id=job_id, ids=ids)


# --------------------------------------------------------------------------- validation
def _str_list(v) -> list[str] | None:
    """Accept a list or a comma/newline separated string; trimmed, unique (case-insensitive), order kept."""
    if v is None:
        return []
    if isinstance(v, str):
        v = [p for chunk in v.splitlines() for p in chunk.split(",")]
    if not isinstance(v, (list, tuple)):
        return None
    out, seen = [], set()
    for item in v:
        if not isinstance(item, (str, int, float)) or isinstance(item, bool):
            return None
        s = str(item).strip()
        if s and s.casefold() not in seen:
            seen.add(s.casefold())
            out.append(s[:100])
    return out


def _parse_weights(v) -> tuple[dict | None, str | None]:
    if not isinstance(v, dict):
        return None, "weights must be an object"
    out = {}
    for k in SCORE_KEYS:
        n = v.get(k)
        if isinstance(n, bool) or n is None:
            return None, f"weight '{k}' is required"
        if isinstance(n, str) and n.strip().lstrip("-").isdigit():
            n = int(n.strip())
        if isinstance(n, float) and n.is_integer():
            n = int(n)
        if not isinstance(n, int) or n < 0:
            return None, f"weight '{k}' must be a non-negative integer"
        out[k] = n
    if set(v) - set(SCORE_KEYS):
        return None, "unknown weight key"
    if sum(out.values()) != 100:
        return None, "weights must sum to 100"
    return out, None


def apply_job_payload(job: Job, data: dict, creating: bool) -> str | None:
    """Validate `data` and copy it onto `job`. Returns an error message or None."""
    if creating or "title" in data:
        title = str(data.get("title") or "").strip()
        if not title:
            return "title is required"
        job.title = title[:200]
    for key, limit in (("department", 150), ("location", 150)):
        if key in data:
            job_val = data.get(key)
            if job_val is not None and not isinstance(job_val, str):
                return f"{key} must be text"
            setattr(job, key, (job_val or "").strip()[:limit])
    if "description" in data:
        if data["description"] is not None and not isinstance(data["description"], str):
            return "description must be text"
        job.description = (data["description"] or "").strip()[:20000]
    if "employment_type" in data:
        if data["employment_type"] not in EMPLOYMENT_TYPES:
            return "invalid employment_type"
        job.employment_type = data["employment_type"]
    if "education_req" in data:
        if data["education_req"] not in EDUCATION_LEVELS:
            return "invalid education_req"
        job.education_req = data["education_req"]
    if "required_years" in data:
        v = data["required_years"]
        try:
            if isinstance(v, bool):
                raise ValueError
            v = float(v if v not in (None, "") else 0)
        except (TypeError, ValueError):
            return "required_years must be a number"
        if not 0 <= v <= 60:
            return "required_years must be between 0 and 60"
        job.required_years = v
    for key in ("required_skills", "nice_skills", "languages_req"):
        if key in data:
            lst = _str_list(data[key])
            if lst is None:
                return f"{key} must be a list of strings"
            setattr(job, key, lst)
    if "weights" in data:
        w, err = _parse_weights(data["weights"])
        if err:
            return err
        job.weights = w
    elif creating:
        job.weights = dict(DEFAULT_WEIGHTS)
    return None


# --------------------------------------------------------------------------- CRUD
def _get_job(job_id: int) -> Job | None:
    return db.session.get(Job, job_id)


@bp.get("/api/jobs")
def list_jobs():
    status = request.args.get("status", "all")
    if status not in ("active", "archived", "all"):
        return api_error("status must be active, archived or all", 400)
    q = Job.query.order_by(Job.created_at.desc(), Job.id.desc())
    if status != "all":
        q = q.filter(Job.status == status)
    jobs = q.all()
    counts = ser.job_counts([j.id for j in jobs])
    out = []
    for j in jobs:
        d = ser.job_dict(j)
        d.update(counts[j.id])
        out.append(d)
    return jsonify(out)


@bp.post("/api/jobs")
def create_job():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("JSON body required", 400)
    job = Job(created_by=current_user.id, status="active")
    err = apply_job_payload(job, data, creating=True)
    if err:
        return api_error(err, 400)
    db.session.add(job)
    db.session.flush()
    log_activity("job_created", "job", job.id, current_user.id, job=job.title)
    db.session.commit()
    return jsonify(ser.job_dict(job)), 201


@bp.get("/api/jobs/<int:job_id>")
def get_job(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    d = ser.job_dict(job)
    d["counts"] = ser.status_counts(job_id)
    return jsonify(d)


@bp.put("/api/jobs/<int:job_id>")
def update_job(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("JSON body required", 400)
    err = apply_job_payload(job, data, creating=False)
    if err:
        db.session.rollback()
        return api_error(err, 400)
    log_activity("job_updated", "job", job.id, current_user.id, job=job.title)
    db.session.commit()
    return jsonify(ser.job_dict(job))


@bp.delete("/api/jobs/<int:job_id>")
def delete_job(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    title = job.title
    log_activity("job_deleted", "job", job_id, current_user.id, job=title)
    db.session.delete(job)
    db.session.commit()
    storage.delete_job_files(job_id)
    return jsonify(ok=True)


@bp.post("/api/jobs/<int:job_id>/archive")
def archive_job(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    data = request.get_json(silent=True) or {}
    archived = data.get("archived", True)
    if not isinstance(archived, bool):
        return api_error("archived must be true or false", 400)
    job.status = "archived" if archived else "active"
    log_activity("job_archived" if archived else "job_updated", "job", job.id, current_user.id, job=job.title)
    db.session.commit()
    return jsonify(ser.job_dict(job))


@bp.post("/api/jobs/<int:job_id>/purge")
def purge_job(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    cands = Candidate.query.filter_by(job_id=job_id).all()
    removed = len(cands)
    for c in cands:
        storage.delete_candidate_file(c)
        db.session.delete(c)
    log_activity("job_purged", "job", job.id, current_user.id, job=job.title, count=removed)
    db.session.commit()
    storage.delete_job_files(job_id)
    return jsonify(removed=removed)


# --------------------------------------------------------------------------- upload / queue
@bp.post("/api/jobs/<int:job_id>/upload")
def upload_cv(job_id: int):
    from ..services.extraction.validate import validate_upload

    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    def reject(reason: str, msg: str | None = None):
        return api_error(msg or reason.replace("_", " "), _UPLOAD_STATUS[reason], reason=reason)

    try:
        f = request.files.get("file")
    except RequestEntityTooLarge:     # above the hard request ceiling (MAX_CONTENT_LENGTH)
        return reject("too_large", "file is larger than the allowed size")
    if f is None or not (f.filename or "").strip():
        return api_error("no file uploaded", 400, reason="empty")

    max_bytes = int(settings_store.get("max_file_mb", 15)) * 1024 * 1024

    try:
        tmp = storage.save_upload(job_id, f.stream, max_bytes)
    except storage.TooLarge:
        return reject("too_large", "file is larger than the allowed size")
    try:
        try:
            ftype, mime = validate_upload(tmp.path, max_bytes)
        except ValueError as exc:
            storage.discard_upload(tmp)
            reason = str(exc)
            if reason not in _UPLOAD_STATUS:
                reason = "corrupt"
            return reject(reason)

        dup = Candidate.query.filter_by(job_id=job_id, file_hash=tmp.sha256).first()
        if dup is not None:
            storage.discard_upload(tmp)
            return api_error("this CV was already uploaded to this job", 409, reason="duplicate",
                             candidate_id=dup.id)

        stored = storage.commit_upload(tmp, job_id, ftype)
    except Exception:
        storage.discard_upload(tmp)
        raise

    name = storage.display_name(f.filename, ftype)
    cand = Candidate(job_id=job_id, original_name=name, stored_name=stored, file_hash=tmp.sha256,
                     file_type=ftype, mime=mime, size_bytes=tmp.size, status=ST_QUEUED, progress=0)
    db.session.add(cand)
    try:
        db.session.flush()
        log_activity("cv_uploaded", "candidate", cand.id, current_user.id, name=name, job=job.title)
        db.session.commit()
    except IntegrityError:   # two parallel uploads of the same file
        db.session.rollback()
        storage.delete_candidate_file(cand)
        return reject("duplicate", "this CV was already uploaded to this job")
    storage.enqueue_candidates([cand.id])
    return jsonify(candidate={"id": cand.id, "original_name": cand.original_name, "status": cand.status}), 201


@bp.post("/api/jobs/<int:job_id>/reanalyze")
def reanalyze_job(job_id: int):
    if _get_job(job_id) is None:
        return api_error("job not found", 404)
    data = request.get_json(silent=True) or {}
    only_failed = bool(data.get("only_failed"))
    statuses = (ST_FAILED,) if only_failed else (ST_DONE, ST_FAILED)
    cands = Candidate.query.filter(Candidate.job_id == job_id, Candidate.status.in_(statuses)).all()
    for c in cands:
        c.status = ST_QUEUED
        c.progress = 0
        c.error = None
    db.session.commit()
    storage.enqueue_candidates([c.id for c in cands])
    return jsonify(queued=len(cands))


@bp.get("/api/jobs/<int:job_id>/status")
def job_status(job_id: int):
    if _get_job(job_id) is None:
        return api_error("job not found", 404)
    rows = (db.session.query(Candidate.id, Candidate.status, Candidate.progress, Candidate.error,
                             Candidate.full_name, Candidate.original_name)
            .filter(Candidate.job_id == job_id).order_by(Candidate.id).all())
    worker_info: dict = {}
    try:
        from ..services.queue_worker import get_worker
        w = get_worker()
        if w is not None:
            worker_info = w.stats()
    except Exception:
        worker_info = {}
    return jsonify(
        queue=ser.status_counts(job_id),
        candidates=[{"id": r.id, "status": r.status, "progress": r.progress or 0, "error": r.error,
                     "name": r.full_name or r.original_name} for r in rows],
        worker=worker_info)


# --------------------------------------------------------------------------- leaderboard / exports
def _filters_or_error():
    try:
        return ser.parse_leaderboard_filters(request.args), None
    except ValueError as exc:
        return None, api_error(str(exc), 400)


@bp.get("/api/jobs/<int:job_id>/leaderboard")
def leaderboard(job_id: int):
    if _get_job(job_id) is None:
        return api_error("job not found", 404)
    filters, err = _filters_or_error()
    if err:
        return err
    rows = ser.leaderboard_rows(job_id, filters)
    return jsonify(rows=rows, total=len(rows))


def _export_lang() -> str:
    lang = request.args.get("lang")
    return lang if lang in UI_LANGS else export.norm_lang(settings_store.get("language", "en"))


@bp.get("/api/jobs/<int:job_id>/export.xlsx")
def export_xlsx(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    filters, err = _filters_or_error()
    if err:
        return err
    data = export.leaderboard_xlsx(ser.leaderboard_rows(job_id, filters), _export_lang())
    return Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="leaderboard-job-{job_id}.xlsx"'})


@bp.get("/api/jobs/<int:job_id>/export.csv")
def export_csv(job_id: int):
    job = _get_job(job_id)
    if job is None:
        return api_error("job not found", 404)
    filters, err = _filters_or_error()
    if err:
        return err
    data = export.leaderboard_csv(ser.leaderboard_rows(job_id, filters), _export_lang())
    return Response(data, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="leaderboard-job-{job_id}.csv"'})
