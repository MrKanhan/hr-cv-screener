"""Login/logout pages and the users API."""
from __future__ import annotations

import functools
import re
from urllib.parse import urlsplit

import bcrypt
from flask import Blueprint, jsonify, redirect, render_template, request
from flask_login import current_user, login_user, logout_user

from ..constants import ROLE_ADMIN, ROLE_HR
from ..extensions import db
from ..models import User, utcnow
from ..security import admin_required, api_error
from ..services.serializers import iso

bp = Blueprint("auth", __name__)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{3,80}$")
MIN_PASSWORD = 8


@functools.lru_cache(maxsize=1)
def _dummy_hash() -> bytes:
    """Valid bcrypt hash used so an unknown username costs the same as a wrong password."""
    return bcrypt.hashpw(b"dummy-password", bcrypt.gensalt())


def safe_next(target: str | None) -> str:
    """Only same-site relative paths are allowed as post-login redirect targets."""
    if not target or not isinstance(target, str):
        return "/"
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    if any(ord(ch) < 32 for ch in target):
        return "/"
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return "/"
    return target


def user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "role": u.role, "active": bool(u.active),
            "created_at": iso(u.created_at), "last_login": iso(u.last_login)}


# --------------------------------------------------------------------------- pages
def _render_login(error: str | None, status: int = 200):
    nxt = safe_next(request.values.get("next"))
    html = render_template("auth/login.html", error=error, next=nxt,
                           username=request.form.get("username", "") if request.method == "POST" else "")
    return html, status


@bp.get("/login")
def login_page():
    if current_user.is_authenticated:
        return redirect(safe_next(request.args.get("next")))
    return _render_login(None)


@bp.post("/login")
def login_post():
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    user = User.query.filter(db.func.lower(User.username) == username.lower()).first() if username else None
    ok = False
    if user is not None:
        ok = user.check_password(password) and user.is_active
    else:
        bcrypt.checkpw(password.encode("utf-8")[:72], _dummy_hash())
    if not ok:
        return _render_login("auth.invalid", 401)
    login_user(user)
    user.last_login = utcnow()
    db.session.commit()
    return redirect(safe_next(request.form.get("next")))


@bp.get("/logout")
def logout():
    logout_user()
    return redirect("/login")


# --------------------------------------------------------------------------- API
@bp.get("/api/me")
def me():
    return jsonify(id=current_user.id, username=current_user.username, role=current_user.role)


@bp.get("/api/users")
@admin_required
def list_users():
    return jsonify([user_dict(u) for u in User.query.order_by(User.id).all()])


def _active_admin_count(exclude_id: int | None = None) -> int:
    q = User.query.filter(User.role == ROLE_ADMIN, User.active.is_(True))
    if exclude_id is not None:
        q = q.filter(User.id != exclude_id)
    return q.count()


def _valid_password(pw) -> bool:
    return isinstance(pw, str) and len(pw) >= MIN_PASSWORD and len(pw.encode("utf-8")) <= 200


@bp.post("/api/users")
@admin_required
def create_user():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip()
    role = data.get("role") or ROLE_HR
    if not _USERNAME_RE.match(username):
        return api_error("username must be 3-80 characters (letters, digits, . _ @ -)", 400)
    if role not in (ROLE_ADMIN, ROLE_HR):
        return api_error("invalid role", 400)
    if not _valid_password(data.get("password")):
        return api_error(f"password must be at least {MIN_PASSWORD} characters", 400)
    if User.query.filter(db.func.lower(User.username) == username.lower()).first():
        return api_error("username already exists", 409)
    u = User(username=username, role=role)
    u.set_password(data["password"])
    db.session.add(u)
    db.session.commit()
    return jsonify(user_dict(u)), 201


@bp.put("/api/users/<int:user_id>")
@admin_required
def update_user(user_id: int):
    u = db.session.get(User, user_id)
    if u is None:
        return api_error("user not found", 404)
    data = request.get_json(silent=True) or {}
    new_role = data.get("role", u.role)
    new_active = data.get("active", u.active)
    if new_role not in (ROLE_ADMIN, ROLE_HR):
        return api_error("invalid role", 400)
    if not isinstance(new_active, bool):
        return api_error("active must be true or false", 400)
    loses_admin = u.role == ROLE_ADMIN and u.active and (new_role != ROLE_ADMIN or not new_active)
    if loses_admin and _active_admin_count(exclude_id=u.id) == 0:
        return api_error("cannot remove the last active admin", 400)
    if u.id == current_user.id and not new_active:
        return api_error("you cannot deactivate yourself", 400)
    u.role, u.active = new_role, new_active
    db.session.commit()
    return jsonify(user_dict(u))


@bp.delete("/api/users/<int:user_id>")
@admin_required
def delete_user(user_id: int):
    u = db.session.get(User, user_id)
    if u is None:
        return api_error("user not found", 404)
    if u.id == current_user.id:
        return api_error("you cannot delete yourself", 400)
    if u.role == ROLE_ADMIN and u.active and _active_admin_count(exclude_id=u.id) == 0:
        return api_error("cannot delete the last admin", 400)
    db.session.delete(u)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/api/users/<int:user_id>/password")
def set_password(user_id: int):
    if not (current_user.is_admin or current_user.id == user_id):
        return api_error("admin only", 403)
    u = db.session.get(User, user_id)
    if u is None:
        return api_error("user not found", 404)
    data = request.get_json(silent=True) or {}
    if not _valid_password(data.get("password")):
        return api_error(f"password must be at least {MIN_PASSWORD} characters", 400)
    u.set_password(data["password"])
    db.session.commit()
    return jsonify(ok=True)
