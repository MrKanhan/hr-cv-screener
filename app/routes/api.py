"""Cross-cutting API endpoints: candidate comparison and background task status."""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..models import Candidate, TaskRun
from ..security import api_error
from ..services.serializers import candidate_compare_item

bp = Blueprint("api", __name__)


@bp.get("/api/compare")
def compare():
    raw = (request.args.get("ids") or "").split(",")
    ids: list[int] = []
    for part in raw:
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            return api_error("ids must be a comma separated list of numbers", 400)
        if int(part) not in ids:
            ids.append(int(part))
    if not 2 <= len(ids) <= 4:
        return api_error("choose between 2 and 4 candidates to compare", 400)
    found = {c.id: c for c in Candidate.query.filter(Candidate.id.in_(ids)).all()}
    if len(found) != len(ids):
        return api_error("candidate not found", 404)
    return jsonify(candidates=[candidate_compare_item(found[i]) for i in ids])


@bp.get("/api/tasks/<int:task_id>")
def task_status(task_id: int):
    t = db.session.get(TaskRun, task_id)
    if t is None:
        return api_error("task not found", 404)
    return jsonify(id=t.id, kind=t.kind, status=t.status, progress=t.progress or 0,
                   message=t.message or "", result=t.result)
