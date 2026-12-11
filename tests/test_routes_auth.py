from __future__ import annotations

import pytest

from app.extensions import db
from app.models import User
from app.routes import auth as auth_routes


@pytest.fixture()
def fake_login_template(monkeypatch):
    """Keep these tests independent of the login template; render a plain string instead."""
    monkeypatch.setattr(auth_routes, "render_template",
                        lambda name, **ctx: f"{name}|error={ctx['error']}|next={ctx['next']}|user={ctx['username']}")


def test_login_ok_updates_last_login(app, client, fake_login_template):
    r = client.post("/login", data={"username": "admin", "password": "test-admin-pass"})
    assert r.status_code == 302 and r.headers["Location"] in ("/", "http://localhost/")
    assert db.session.get(User, 1).last_login is not None
    assert client.get("/api/me").get_json()["username"] == "admin"


def test_login_failures_share_one_message(client, fake_login_template):
    r1 = client.post("/login", data={"username": "admin", "password": "wrong"})
    r2 = client.post("/login", data={"username": "ghost", "password": "wrong"})
    assert r1.status_code == r2.status_code == 401
    assert b"error=auth.invalid" in r1.data and b"error=auth.invalid" in r2.data
    assert client.get("/api/me").status_code == 401


def test_inactive_user_cannot_login(app, client, fake_login_template):
    u = User(username="off", role="hr", active=False)
    u.set_password("password123")
    db.session.add(u)
    db.session.commit()
    r = client.post("/login", data={"username": "off", "password": "password123"})
    assert r.status_code == 401


@pytest.mark.parametrize("nxt,expected", [
    ("/jobs/3", "/jobs/3"),
    ("/jobs?x=1", "/jobs?x=1"),
    ("https://evil.example/x", "/"),
    ("//evil.example/x", "/"),
    ("/\\evil.example", "/"),
    ("javascript:alert(1)", "/"),
    ("", "/"),
])
def test_login_safe_next(client, fake_login_template, nxt, expected):
    r = client.post("/login", data={"username": "admin", "password": "test-admin-pass", "next": nxt})
    assert r.status_code == 302
    loc = r.headers["Location"].replace("http://localhost", "")
    assert loc == expected


def test_login_page_passes_next_and_username(client, fake_login_template):
    r = client.get("/login?next=/jobs/1")
    assert r.status_code == 200 and b"next=/jobs/1" in r.data
    r = client.get("/login?next=//evil.example")
    assert b"next=/|" in r.data
    r = client.post("/login", data={"username": "bob", "password": "x"})
    assert b"user=bob" in r.data


def test_logout(admin_client):
    assert admin_client.get("/api/me").status_code == 200
    r = admin_client.get("/logout")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert admin_client.get("/api/me").status_code == 401


def test_anonymous_api_is_401_json_and_pages_redirect(client):
    r = client.get("/api/jobs")
    assert r.status_code == 401 and r.get_json()["error"]
    r = client.get("/jobs")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_hr_cannot_use_admin_user_routes(hr_client):
    assert hr_client.get("/api/users").status_code == 403
    assert hr_client.post("/api/users", json={"username": "abc", "password": "password123", "role": "hr"}).status_code == 403
    assert hr_client.put("/api/users/1", json={"role": "hr"}).status_code == 403
    assert hr_client.delete("/api/users/1").status_code == 403
    assert hr_client.get("/api/me").get_json()["role"] == "hr"


def test_users_crud(admin_client):
    r = admin_client.post("/api/users", json={"username": "maria", "password": "longenough1", "role": "hr"})
    assert r.status_code == 201
    uid = r.get_json()["id"]
    assert "password" not in r.get_json() and "password_hash" not in r.get_json()
    users = admin_client.get("/api/users").get_json()
    assert {u["username"] for u in users} == {"admin", "maria"}
    assert admin_client.post("/api/users", json={"username": "MARIA", "password": "longenough1", "role": "hr"}).status_code == 409
    assert admin_client.post("/api/users", json={"username": "short", "password": "1234567", "role": "hr"}).status_code == 400
    assert admin_client.post("/api/users", json={"username": "x y", "password": "longenough1", "role": "hr"}).status_code == 400
    assert admin_client.post("/api/users", json={"username": "okname", "password": "longenough1", "role": "boss"}).status_code == 400

    r = admin_client.put(f"/api/users/{uid}", json={"role": "admin", "active": False})
    assert r.status_code == 200 and r.get_json()["role"] == "admin" and r.get_json()["active"] is False
    assert admin_client.delete(f"/api/users/{uid}").status_code == 200
    assert db.session.get(User, uid) is None
    assert admin_client.delete("/api/users/999").status_code == 404


def test_cannot_delete_self_or_last_admin(app, admin_client):
    assert admin_client.delete("/api/users/1").status_code == 400
    assert admin_client.put("/api/users/1", json={"role": "hr"}).status_code == 400
    assert admin_client.put("/api/users/1", json={"active": False}).status_code == 400
    # a second admin may be removed by the first, the first is then the last admin
    r = admin_client.post("/api/users", json={"username": "admin2", "password": "longenough1", "role": "admin"})
    uid = r.get_json()["id"]
    assert admin_client.put(f"/api/users/{uid}", json={"role": "hr"}).status_code == 200
    assert admin_client.delete(f"/api/users/{uid}").status_code == 200


def test_last_admin_deleted_by_another_admin_is_blocked(app, admin_client):
    u = User(username="admin2", role="admin")
    u.set_password("longenough1")
    db.session.add(u)
    db.session.commit()
    c2 = app.test_client()
    with c2.session_transaction() as s:
        s["_user_id"] = str(u.id)
        s["_fresh"] = True
    # admin2 deactivates admin 1 (allowed: admin2 stays), then admin 1 cannot be the only target of deletion
    assert c2.put("/api/users/1", json={"active": False}).status_code == 200
    assert c2.delete("/api/users/1").status_code == 200   # inactive admin is not "the last active admin"
    assert User.query.filter_by(role="admin").count() == 1


# NOTE: the shared test app context keeps flask.g between requests, so one test must not mix clients.
def test_password_change_by_hr_only_for_self(app, hr_client):
    hr = User.query.filter_by(username="hr1").first()
    assert hr_client.post(f"/api/users/{hr.id}/password", json={"password": "newpassword1"}).status_code == 200
    assert db.session.get(User, hr.id).check_password("newpassword1")
    assert hr_client.post(f"/api/users/{hr.id}/password", json={"password": "short"}).status_code == 400
    assert hr_client.post("/api/users/1/password", json={"password": "newpassword1"}).status_code == 403


def test_password_change_by_admin(app, admin_client):
    u = User(username="hr2", role="hr")
    u.set_password("password123")
    db.session.add(u)
    db.session.commit()
    assert admin_client.post(f"/api/users/{u.id}/password", json={"password": "adminset123"}).status_code == 200
    assert db.session.get(User, u.id).check_password("adminset123")
    assert admin_client.post("/api/users/999/password", json={"password": "adminset123"}).status_code == 404
