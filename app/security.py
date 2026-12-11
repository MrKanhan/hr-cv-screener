"""Auth helpers shared by all blueprints."""
from __future__ import annotations

from functools import wraps

from flask import jsonify
from flask_login import current_user


def api_error(message: str, status: int = 400, **extra):
    """Uniform JSON error: {"error": "<message>", ...}. The UI shows `error` in a toast."""
    body = {"error": message}
    body.update(extra)
    resp = jsonify(body)
    resp.status_code = status
    return resp


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return api_error("authentication required", 401)
        if not current_user.is_admin:
            return api_error("admin only", 403)
        return fn(*args, **kwargs)
    return wrapper
