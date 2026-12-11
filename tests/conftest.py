"""Shared pytest fixtures. Every test runs against a fresh in-memory database with the worker disabled and
no network access (AI providers and embeddings must be mocked by the tests that need them)."""
from __future__ import annotations

import pytest

from app import create_app
from app.extensions import db as _db


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "START_WORKER": False,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "WTF_CSRF_ENABLED": False,
        "UPLOAD_DIR": tmp_path / "uploads",
        "DATA_DIR": tmp_path / "data",
        "SERVER_NAME": "localhost",
    })
    from flask import g, request_started

    def _reset_login_cache(sender, **extra):
        # the fixture keeps one app context open, so flask.g survives between requests; drop Flask-Login's
        # cached user so admin_client and hr_client can be used in the same test
        g.pop("_login_user", None)

    request_started.connect(_reset_login_cache, app)
    with app.app_context():
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, user_id: int):
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


@pytest.fixture()
def admin_client(app):
    """Test client logged in as the seeded admin (id 1, password 'test-admin-pass')."""
    c = app.test_client()
    _login(c, 1)
    return c


@pytest.fixture()
def hr_client(app):
    """Test client logged in as a non-admin HR user."""
    from app.models import User
    u = User(username="hr1", role="hr")
    u.set_password("hr-pass-123")
    _db.session.add(u)
    _db.session.commit()
    c = app.test_client()
    _login(c, u.id)
    return c


@pytest.fixture()
def sample_job(app):
    from app.models import Job
    job = Job(
        title="Python Developer", department="IT", location="Erbil", required_years=3,
        required_skills=["Python", "Flask", "SQL"], nice_skills=["Docker"], education_req="bachelor",
        languages_req=["English", "Kurdish"], description="Build and maintain Flask web applications.",
    )
    _db.session.add(job)
    _db.session.commit()
    return job
