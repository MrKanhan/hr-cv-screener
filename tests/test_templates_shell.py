"""Server-rendered shell: direction / language / Bootstrap build selection, sidebar, auth chrome."""
from __future__ import annotations

import re

import pytest
from flask import render_template
from flask_login import login_user

from app.extensions import db
from app.models import User
from app.services import settings_store

LINK_HREF = re.compile(r'<link id="bs-css"[^>]*?\shref="([^"]+)"')
PAGES = [
    ("dashboard.html", {}, "/"),
    ("jobs/list.html", {}, "/jobs"),
    ("jobs/form.html", {"job_id": None}, "/jobs/new"),
    ("jobs/form.html", {"job_id": 7}, "/jobs/7/edit"),
]


def render(app, template, path, ctx, user=True):
    with app.test_request_context(path):
        if user:
            login_user(db.session.get(User, 1))
        return render_template(template, **ctx)


def bootstrap_href(html: str) -> str:
    m = LINK_HREF.search(html)
    assert m, "bootstrap <link id=bs-css> not found"
    return m.group(1)


@pytest.mark.parametrize("template,ctx,path", PAGES)
def test_english_pages_are_ltr(app, template, ctx, path):
    html = render(app, template, path, ctx)
    assert '<html lang="en" dir="ltr"' in html
    href = bootstrap_href(html)
    assert href.endswith("bootstrap.min.css") and "rtl" not in href
    assert "/static/css/app.css" in html and "/static/js/app.js" in html


@pytest.mark.parametrize("lang", ["ar", "ckb"])
@pytest.mark.parametrize("template,ctx,path", PAGES)
def test_rtl_languages_switch_direction_and_css(app, lang, template, ctx, path):
    settings_store.set_one("language", lang)
    html = render(app, template, path, ctx)
    assert f'<html lang="{lang}" dir="rtl"' in html
    assert bootstrap_href(html).endswith("bootstrap.rtl.min.css")


def test_login_page_standalone_in_rtl(app):
    settings_store.set_one("language", "ckb")
    html = render(app, "auth/login.html", "/login", {"error": None, "next": "/jobs", "username": ""}, user=False)
    assert 'dir="rtl"' in html and bootstrap_href(html).endswith("bootstrap.rtl.min.css")
    assert 'id="sidebar"' not in html                      # no app chrome for anonymous visitors
    assert 'name="csrf_token"' in html and 'name="next" value="/jobs"' in html
    assert 'action="/login"' in html and 'name="username"' in html and 'name="password"' in html
    assert "js/pages/login.js" in html
    assert 'data-lang="en"' in html and 'data-lang="ar"' in html and 'data-lang="ckb"' in html


def test_login_error_uses_i18n_key(app):
    html = render(app, "auth/login.html", "/login", {"error": "auth.invalid", "next": "", "username": "bob"}, user=False)
    assert 'role="alert"' in html and 'data-i18n="auth.invalid"' in html
    assert 'value="bob"' in html
    # free text errors fall back to the generic translated key instead of leaking untranslated text
    html = render(app, "auth/login.html", "/login", {"error": "Wrong password!", "next": "", "username": ""}, user=False)
    assert 'data-i18n="auth.invalid"' in html and "Wrong password!" not in html


def test_shell_chrome_and_user_data_attributes(app):
    html = render(app, "dashboard.html", "/", {})
    assert 'id="sidebar"' in html and 'class="skip-link" href="#main"' in html and 'id="main"' in html
    assert 'name="csrf-token"' in html
    assert 'data-auth="1"' in html and 'data-user-id="1"' in html and 'data-role="admin"' in html
    assert 'href="/settings"' in html and 'href="/jobs"' in html and 'href="/logout"' in html
    # dashboard link is the current page, jobs is not
    assert re.search(r'href="/"[^>]*aria-current="page"', html)
    assert not re.search(r'href="/jobs"[^>]*aria-current="page"', html)
    assert "js/pages/dashboard.js" in html and "css/pages/dashboard.css" in html


def test_jobs_nav_item_is_active_on_job_pages(app):
    html = render(app, "jobs/list.html", "/jobs", {})
    assert re.search(r'href="/jobs"[^>]*aria-current="page"', html)
    html = render(app, "jobs/form.html", "/jobs/3/edit", {"job_id": 3})
    assert re.search(r'href="/jobs"[^>]*aria-current="page"', html)
    assert 'data-job-id="3"' in html


def test_theme_preference_rendered_from_settings(app):
    settings_store.set_one("theme", "dark")
    html = render(app, "dashboard.html", "/", {})
    assert 'data-bs-theme="dark"' in html and 'data-theme-default="dark"' in html
    settings_store.set_one("theme", "auto")
    assert 'data-theme-default="auto"' in render(app, "dashboard.html", "/", {})


def test_pages_have_no_cdn_links_and_load_vendor_assets_locally(app):
    html = render(app, "jobs/form.html", "/jobs/new", {"job_id": None})
    assert not re.search(r'(?:src|href)="(?:https?:)?//', html)
    for asset in ("vendor/jquery/jquery.min.js", "vendor/bootstrap/bootstrap.bundle.min.js",
                  "vendor/sweetalert2/sweetalert2.all.min.js", "vendor/chartjs/chart.umd.min.js",
                  "vendor/datatables/dataTables.min.js", "vendor/bootstrap-icons/bootstrap-icons.min.css"):
        assert asset in html, asset


def test_pages_served_through_routes(admin_client):
    for url, marker in (("/", "dashboard.js"), ("/jobs", "jobs_list.js"), ("/jobs/new", "job_form.js")):
        r = admin_client.get(url)
        assert r.status_code == 200, url
        assert marker in r.get_data(as_text=True)


def test_login_page_route_is_public(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert 'id="login-form"' in r.get_data(as_text=True)
