"""Candidate page + API: detail, file/text, retry, HR actions, feedback, PDF report."""
from __future__ import annotations

import math
import re

from flask import Blueprint, Response, jsonify, render_template, request, send_file
from flask_login import current_user

from ..constants import (
    FB_FLAG_WRONG, FB_HIRE, FB_MISTAKE_MISSED, FB_REJECT, FB_SCORE_ADJUST, FB_SHORTLIST,
    HR_STATUSES, ST_ANALYZING, ST_EXTRACTING, ST_QUEUED, UI_LANGS,
)
from ..extensions import db
from ..models import Candidate, log_activity
from ..security import api_error
from ..services import export, serializers as ser, settings_store, storage
from ..services.local.feedback import record_feedback

bp = Blueprint("candidates", __name__)

_HR_ACTIONS = {"shortlisted": ("shortlisted", FB_SHORTLIST), "rejected": ("rejected", FB_REJECT),
               "hired": ("hired", FB_HIRE)}
_MAX_NOTES = 10000


def _get(candidate_id: int) -> Candidate | None:
    return db.session.get(Candidate, candidate_id)


def _not_found():
    return api_error("candidate not found", 404)


def _name(c: Candidate) -> str:
    return ser.candidate_name(c)


# --------------------------------------------------------------------------- page
@bp.get("/candidates/<int:candidate_id>")
def candidate_page(candidate_id: int):
    if _get(candidate_id) is None:
        return _not_found()
    return render_template("candidates/detail.html", candidate_id=candidate_id)


# --------------------------------------------------------------------------- read
@bp.get("/api/candidates/<int:candidate_id>")
def candidate_detail(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    return jsonify(ser.candidate_detail(c))


@bp.get("/api/candidates/<int:candidate_id>/file")
def candidate_file(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    path = storage.candidate_path(c)
    if path is None or not path.is_file():
        return api_error("file not found", 404)
    safe_name = re.sub(r'[^\w.\- ]', "_", c.original_name or path.name)[:150] or path.name
    resp = send_file(path, mimetype=c.mime or "application/octet-stream", as_attachment=False,
                     download_name=safe_name, conditional=True)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.get("/api/candidates/<int:candidate_id>/text")
def candidate_text(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    return jsonify(text=c.raw_text or "", ocr_meta=c.ocr_meta)


# --------------------------------------------------------------------------- pipeline actions
def _requeue(c: Candidate):
    if c.status in (ST_EXTRACTING, ST_ANALYZING):
        return api_error("this CV is being processed right now", 409)
    c.status = ST_QUEUED
    c.progress = 0
    c.error = None
    db.session.commit()
    storage.enqueue_candidates([c.id])
    return jsonify(status=ST_QUEUED)


@bp.post("/api/candidates/<int:candidate_id>/retry")
def retry_candidate(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    return _requeue(c)


@bp.post("/api/candidates/<int:candidate_id>/reanalyze")
def reanalyze_candidate(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    return _requeue(c)


@bp.delete("/api/candidates/<int:candidate_id>")
def delete_candidate(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    name, job_title = _name(c), (c.job.title if c.job else "")
    storage.delete_candidate_file(c)
    log_activity("candidate_deleted", "candidate", c.id, current_user.id, name=name, job=job_title)
    db.session.delete(c)
    db.session.commit()
    return jsonify(ok=True)


# --------------------------------------------------------------------------- HR actions
@bp.post("/api/candidates/<int:candidate_id>/status")
def set_hr_status(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    new = data.get("hr_status")
    if new not in HR_STATUSES:
        return api_error("invalid hr_status", 400)
    if new == c.hr_status:
        return jsonify(ser.candidate_detail(c))
    c.hr_status = new
    if new in _HR_ACTIONS:
        action, fb_type = _HR_ACTIONS[new]
        log_activity(action, "candidate", c.id, current_user.id, name=_name(c),
                     job=c.job.title if c.job else "", score=ser.rnd(c.effective_score))
        record_feedback(c, fb_type, {"hr_status": new}, user_id=current_user.id, commit=True)
    else:   # back to "new": nothing to learn from
        db.session.commit()
    return jsonify(ser.candidate_detail(c))


@bp.post("/api/candidates/<int:candidate_id>/notes")
def set_notes(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    notes = data.get("notes", "")
    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        return api_error("notes must be text", 400)
    if len(notes) > _MAX_NOTES:
        return api_error(f"notes are limited to {_MAX_NOTES} characters", 400)
    c.notes = notes
    db.session.commit()
    return jsonify(notes=c.notes)


@bp.post("/api/candidates/<int:candidate_id>/score-adjust")
def score_adjust(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    if data.get("clear"):
        c.hr_score = None
        c.hr_score_reason = None
        db.session.commit()
        return jsonify(ser.candidate_detail(c))
    score = data.get("score")
    if isinstance(score, bool) or score is None or score == "":
        return api_error("score is required (0-100)", 400)
    try:
        score = float(score)
    except (TypeError, ValueError):
        return api_error("score must be a number between 0 and 100", 400)
    if not math.isfinite(score) or not 0 <= score <= 100:
        return api_error("score must be a number between 0 and 100", 400)
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return api_error("a reason is required", 400)
    reason = reason.strip()[:1000]
    score = round(score, 1)
    c.hr_score = score
    c.hr_score_reason = reason
    log_activity("score_adjusted", "candidate", c.id, current_user.id, name=_name(c),
                 job=c.job.title if c.job else "", score=score)
    record_feedback(c, FB_SCORE_ADJUST, {"score": score, "reason": reason}, user_id=current_user.id, commit=True)
    return jsonify(ser.candidate_detail(c))


@bp.post("/api/candidates/<int:candidate_id>/feedback")
def candidate_feedback(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    data = request.get_json(silent=True) or {}
    ftype = data.get("type")
    if ftype == FB_FLAG_WRONG:
        flags = (c.analysis or {}).get("red_flags") if isinstance(c.analysis, dict) else None
        idx = data.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or not flags or not 0 <= idx < len(flags):
            return api_error("index must point to an existing red flag", 400)
        payload = {"index": idx, "flag": flags[idx]}
        if isinstance(data.get("detail"), str) and data["detail"].strip():
            payload["detail"] = data["detail"].strip()[:1000]
    elif ftype == FB_MISTAKE_MISSED:
        detail = data.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            return api_error("detail is required", 400)
        payload = {"detail": detail.strip()[:1000]}
    else:
        return api_error("type must be flag_wrong or mistake_missed", 400)
    fb = record_feedback(c, ftype, payload, user_id=current_user.id, commit=True)
    return jsonify(ok=True, id=fb.id), 201


# --------------------------------------------------------------------------- report
@bp.get("/api/candidates/<int:candidate_id>/report.pdf")
def candidate_report(candidate_id: int):
    c = _get(candidate_id)
    if c is None:
        return _not_found()
    lang = request.args.get("lang")
    if lang not in UI_LANGS:
        lang = export.norm_lang(settings_store.get("language", "en"))
    data = export.candidate_pdf(c, lang)
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="candidate-{c.id}-report.pdf"'})
