"""Local model management API (admin only). Thin layer over the facade `app/services/local/service.py`.

The facade is imported lazily: when it is missing (or raises LocalModelUnavailable) the endpoints answer
503 {"error": "local model not available", "reason": ...}. `/api/tasks/<id>` lives in another blueprint.
"""
from __future__ import annotations

import logging
from datetime import datetime

from flask import Blueprint, Response, request

from ..extensions import db
from ..models import Job
from ..security import admin_required, api_error

log = logging.getLogger("hrcv.local_model")
bp = Blueprint("local_model", __name__, url_prefix="/api/local-model")

MAX_IMPORT_BYTES = 20 * 1024 * 1024


def _unavailable(reason) -> Response:
    return api_error("local model not available", 503, available=False, reason=str(reason)[:300])


def _service():
    from ..services.local import service
    return service


def _call(fn_name: str, *args, **kwargs):
    """Run a facade function. Returns (result, None) or (None, error_response)."""
    try:
        svc = _service()
        fn = getattr(svc, fn_name)
    except (ImportError, AttributeError) as e:
        return None, _unavailable(e)
    try:
        return fn(*args, **kwargs), None
    except ImportError as e:   # lazy heavy dependency (sentence-transformers, lightgbm...) missing
        return None, _unavailable(e)
    except LookupError as e:
        if type(e) is not LookupError:   # KeyError/IndexError are bugs, not "not found"
            log.exception("local model call %s failed", fn_name)
            return None, api_error("local model error: " + type(e).__name__, 500)
        return None, api_error(str(e.args[0]) if e.args else "not found", 404)
    except ValueError as e:
        return None, api_error(str(e) or "invalid request", 400)
    except Exception as e:
        if type(e).__name__ == "LocalModelUnavailable":
            return None, _unavailable(e)
        log.exception("local model call %s failed", fn_name)
        return None, api_error("local model error: " + (str(e) or type(e).__name__)[:200], 500)


def _json() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _user_id():
    from flask_login import current_user
    return current_user.id


@bp.get("/status")
@admin_required
def status():
    """Informational: when the local model is unavailable this still answers 200 with available=false, so the
    Settings page can explain why instead of logging a failed request."""
    res, err = _call("status")
    if err is not None and err.status_code == 503:
        body = err.get_json(silent=True) or {}
        return {"available": False, "reason": body.get("reason") or body.get("error"), "active_version": None,
                "feedback": {"total": 0, "pending": 0, "by_type": {}}, "auto_retrain": False,
                "auto_retrain_every": 50, "embedding_model": "", "ollama": {"available": False, "models": []}}
    return err if err else res


@bp.post("/retrain")
@admin_required
def retrain():
    res, err = _call("start_retrain", _user_id())
    return err if err else {"task_id": res}


@bp.get("/versions")
@admin_required
def versions():
    res, err = _call("list_versions")
    if err:
        return err
    from flask import jsonify
    return jsonify(res)


@bp.post("/versions/<int:version_id>/activate")
@admin_required
def activate(version_id: int):
    res, err = _call("activate_version", version_id)
    return err if err else res


@bp.post("/compare")
@admin_required
def compare():
    body = _json()
    job_id = body.get("job_id")
    if isinstance(job_id, bool) or not isinstance(job_id, int):
        return api_error("job_id is required", 400, field="job_id")
    if db.session.get(Job, job_id) is None:
        return api_error("job not found", 404)
    ids = body.get("candidate_ids")
    if ids is not None:
        if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids) \
                or len(ids) > 500:
            return api_error("candidate_ids must be a list of ids", 400, field="candidate_ids")
        ids = ids or None
    res, err = _call("start_compare", job_id, ids, _user_id())
    return err if err else {"task_id": res}


@bp.get("/fairness")
@admin_required
def fairness():
    res, err = _call("fairness")
    return err if err else res


@bp.get("/export-training")
@admin_required
def export_training():
    res, err = _call("export_training_jsonl")
    if err:
        return err
    name = f"training_feedback_{datetime.utcnow():%Y%m%d}.jsonl"
    return Response(res, mimetype="application/x-ndjson",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.post("/import-training")
@admin_required
def import_training():
    f = request.files.get("file")
    if f is None or not f.filename:
        return api_error("file is required", 400, field="file")
    data = f.read(MAX_IMPORT_BYTES + 1)
    if len(data) > MAX_IMPORT_BYTES:
        return api_error("file is larger than 20 MB", 413)
    if not data.strip():
        return api_error("file is empty", 400)
    res, err = _call("import_training_jsonl", data)
    return err if err else res


@bp.get("/export-model")
@admin_required
def export_model():
    res, err = _call("export_model_zip")
    if err:
        return err
    data, filename = res
    safe = "".join(c for c in str(filename) if c.isalnum() or c in "._-") or "model.zip"
    return Response(data, mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@bp.put("/auto-retrain")
@admin_required
def auto_retrain():
    body = _json()
    enabled, every = body.get("enabled"), body.get("every")
    if not isinstance(enabled, bool):
        return api_error("enabled must be true or false", 400, field="enabled")
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 100000:
        return api_error("every must be a whole number between 1 and 100000", 400, field="every")
    res, err = _call("set_auto_retrain", enabled, every)
    return err if err else res
