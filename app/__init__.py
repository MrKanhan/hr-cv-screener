"""Application factory."""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from flask import Flask, jsonify, redirect, request, url_for
from flask_login import current_user

from .config import BASE_DIR, Config, ensure_env_file
from .extensions import csrf, db, login_manager

log = logging.getLogger("hrcv")

# endpoints reachable without logging in
_PUBLIC_ENDPOINTS = {"auth.login", "static", "auth.login_page", "auth.login_post"}


def create_app(overrides: dict | None = None) -> Flask:
    ensure_env_file()
    app = Flask(__name__, static_folder="static", template_folder="templates")
    cfg = Config()
    app.config.from_mapping({k: v for k, v in vars(cfg).items() if k.isupper()})
    if overrides:
        app.config.update(overrides)
    # Paths used by services (always absolute Path objects)
    for k in ("DATA_DIR", "UPLOAD_DIR", "MODELS_DIR", "PROMPTS_DIR", "TRAINING_DIR"):
        app.config[k] = Path(app.config[k])
        app.config[k].mkdir(parents=True, exist_ok=True)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    uri = str(app.config["SQLALCHEMY_DATABASE_URI"])
    if uri in ("sqlite://", "sqlite:///:memory:"):
        # in-memory DB (tests): every connection must share the same single connection or tables vanish
        from sqlalchemy.pool import StaticPool
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            "poolclass": StaticPool, "connect_args": {"check_same_thread": False}}

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login_page"

    @login_manager.user_loader
    def _load_user(uid):
        from .models import User
        return db.session.get(User, int(uid))

    @login_manager.unauthorized_handler
    def _unauth():
        if request.path.startswith("/api/"):
            return jsonify(error="authentication required"), 401
        return redirect(url_for("auth.login_page", next=request.path))

    from .routes import register_blueprints
    register_blueprints(app)

    @app.before_request
    def _require_login():
        if request.endpoint in _PUBLIC_ENDPOINTS or request.endpoint is None:
            return None
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        return None

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")   # PDF preview iframe is same-origin
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    def _json_error(status, msg):
        def handler(e):
            if request.path.startswith("/api/"):
                return jsonify(error=getattr(e, "description", msg) if status != 500 else msg), status
            if status in (403, 404, 500):
                from flask import render_template
                try:
                    return render_template(f"errors/{status}.html"), status
                except Exception:  # never let the error page itself fail
                    log.exception("error page %s failed to render", status)
            return e
        return handler

    for code, msg in ((400, "bad request"), (403, "forbidden"), (404, "not found"), (405, "method not allowed"),
                      (413, "file too large"), (500, "internal server error")):
        app.register_error_handler(code, _json_error(code, msg))

    from .routes_ctx import init_template_context
    init_template_context(app)

    from . import models  # noqa: F401  (register all tables on the metadata before create_all)

    with app.app_context():
        db.create_all()
        _seed(app)

    _start_background(app)
    return app


def _seed(app: Flask) -> None:
    """First run: default settings are served from constants; create the admin user if no user exists."""
    from .constants import ROLE_ADMIN
    from .models import User

    if User.query.count() == 0:
        username = os.environ.get("ADMIN_USERNAME", "admin")
        if app.config.get("TESTING"):
            password = app.config.get("TEST_ADMIN_PASSWORD", "test-admin-pass")
        else:
            password = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(9)
        u = User(username=username, role=ROLE_ADMIN)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        if not os.environ.get("ADMIN_PASSWORD") and not app.config.get("TESTING"):
            note = app.config["DATA_DIR"] / "first_run_admin.txt"
            note.write_text(f"username: {username}\npassword: {password}\n"
                            "Change this password in Settings -> Users, then delete this file.\n", encoding="utf-8")
            print("=" * 60)
            print(f" First run: admin account created -> {username} / {password}")
            print(f" (also saved to {note})")
            print("=" * 60)


def _start_background(app: Flask) -> None:
    """Start the queue worker once per process (never in the Werkzeug reloader parent, never in tests)."""
    if not app.config.get("START_WORKER") or app.config.get("TESTING"):
        return
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    try:
        from .services.queue_worker import init_worker
    except ImportError:
        log.warning("queue worker module not available yet")
        return
    init_worker(app)
