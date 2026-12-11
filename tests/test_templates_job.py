"""Render tests for the job detail, candidate detail and compare pages + i18n coverage of their namespaces."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from flask import render_template, render_template_string
from flask_login import login_user

from app.extensions import db

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
SRC = APP_DIR / "static" / "i18n" / "src"
LANGS = ("en", "ar", "ckb")
SOURCES = ("job_detail", "candidate")
MY_NS = ("job", "upload", "lb", "cand", "cmp")

TEMPLATES = [
    APP_DIR / "templates" / "jobs" / "detail.html",
    APP_DIR / "templates" / "candidates" / "detail.html",
    APP_DIR / "templates" / "candidates" / "compare.html",
]
SCRIPTS = [
    APP_DIR / "static" / "js" / "pages" / "job_detail.js",
    APP_DIR / "static" / "js" / "pages" / "candidate_detail.js",
    APP_DIR / "static" / "js" / "pages" / "compare.js",
]
STYLES = [
    APP_DIR / "static" / "css" / "pages" / "job_detail.css",
    APP_DIR / "static" / "css" / "pages" / "candidate.css",
    APP_DIR / "static" / "css" / "pages" / "compare.css",
]

# keys built dynamically in the page scripts (prefix + enum value)
SCORE_KEYS = ("skills", "experience", "education", "languages", "cv_quality")
DYNAMIC_KEYS = (
    [f"cand.sub.{k}" for k in SCORE_KEYS]
    + [f"cand.lang.{k}" for k in ("en", "ar", "ckb", "mixed")]
    + [f"upload.reason.{k}" for k in ("too_large", "empty", "unsupported_type", "corrupt", "duplicate", "unknown")]
    + [f"job.queue.{k}" for k in ("queued", "extracting", "analyzing", "done", "failed")]
)


def _load(name: str, lang: str) -> dict:
    return json.loads((SRC / f"{name}.{lang}.json").read_text(encoding="utf-8"))


def _all_keys(lang: str) -> dict:
    merged: dict = {}
    for name in SOURCES:
        merged.update(_load(name, lang))
    return merged


@pytest.fixture()
def base_ok(app):
    """Skip when base.html is missing or does not render yet (owned by the shell agent)."""
    if not (APP_DIR / "templates" / "base.html").exists():
        pytest.skip("base.html not written yet")
    try:
        with app.test_request_context("/"):
            login_user(db.session.get(_user_model(), 1))
            render_template_string('{% extends "base.html" %}')
    except Exception as exc:  # noqa: BLE001 - any failure inside base.html is not ours
        pytest.skip(f"base.html does not render yet: {exc!r}")


def _user_model():
    from app.models import User
    return User


def _render(app, template: str, **ctx) -> str:
    with app.test_request_context("/"):
        login_user(db.session.get(_user_model(), 1))
        return render_template(template, **ctx)


NO_CDN = re.compile(r"""(?:src|href)\s*=\s*["']\s*(?:https?:)?//""", re.I)


def test_job_detail_renders(app, base_ok):
    html = _render(app, "jobs/detail.html", job_id=7)
    for needle in ('id="job-page"', 'data-job-id="7"', 'id="dropZone"', 'id="fileInput"', "multiple",
                   'id="queueCounters"', 'id="queueList"', 'id="lbTable"', 'id="lbFilters"', 'id="lbCards"',
                   'id="fMinScore"', 'id="btnExportXlsx"', 'js-compare-btn', 'href="/jobs/7/edit"'):
        assert needle in html, needle
    assert "js/pages/job_detail.js" in html
    assert "css/pages/job_detail.css" in html
    assert not NO_CDN.search(html)


def test_candidate_detail_renders(app, base_ok):
    html = _render(app, "candidates/detail.html", candidate_id=42)
    for needle in ('id="cand-page"', 'data-candidate-id="42"', 'id="radarChart"', 'id="hrPanel"', 'id="rawText"',
                   'id="filePreview"', 'id="flagsList"', 'id="mistakesList"', 'id="btnAdjust"', 'id="btnDelete"',
                   'id="matchedSkills"', 'id="missingSkills"'):
        assert needle in html, needle
    assert "js/pages/candidate_detail.js" in html
    assert "css/pages/candidate.css" in html
    assert not NO_CDN.search(html)


@pytest.mark.parametrize("ids", ["1,2,3", [1, 2, 3], (1, 2, 3)])
def test_compare_renders(app, base_ok, ids):
    html = _render(app, "candidates/compare.html", job_id=5, ids=ids)
    for needle in ('id="cmp-page"', 'data-job-id="5"', 'data-ids="1,2,3"', 'id="cmpTable"', 'id="cmpRadar"'):
        assert needle in html, needle
    assert "js/pages/compare.js" in html
    assert "css/pages/compare.css" in html
    assert not NO_CDN.search(html)


def test_static_files_exist_and_have_no_cdn():
    for p in SCRIPTS + STYLES:
        assert p.exists(), p
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org)", text), f"external URL in {p.name}"


@pytest.mark.parametrize("name", SOURCES)
def test_i18n_key_sets_identical(name):
    en, ar, ckb = (_load(name, lang) for lang in LANGS)
    assert set(en) == set(ar) == set(ckb)
    for lang, data in zip(LANGS, (en, ar, ckb)):
        for k, v in data.items():
            assert isinstance(v, str) and v.strip(), f"{lang}:{k} is empty"
            assert k.split(".")[0] in MY_NS, f"{k} is outside the ui-job namespaces"


def test_i18n_placeholders_match():
    en = _all_keys("en")
    for lang in ("ar", "ckb"):
        other = _all_keys(lang)
        for k, v in en.items():
            assert set(re.findall(r"\{(\w+)\}", v)) == set(re.findall(r"\{(\w+)\}", other[k])), f"{lang}:{k}"


def test_i18n_scripts_are_right():
    ar, ckb = _all_keys("ar"), _all_keys("ckb")
    assert any(re.search(r"[؀-ۿ]", v) for v in ar.values())
    # Sorani letters must appear and Arabic-only variants (ي ك) must not be used in Kurdish text
    joined = "".join(ckb.values())
    for ch in "ڕڵۆێە":
        assert ch in joined, ch
    assert "ي" not in joined and "ك" not in joined


def _used_keys() -> set[str]:
    keys: set[str] = set()
    for p in TEMPLATES:
        text = p.read_text(encoding="utf-8")
        keys |= set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', text))
        keys |= set(re.findall(r"{% block title %}([a-z_.]+){% endblock %}", text))
    lit = re.compile(r"""['"]((?:%s)\.[a-z0-9_.]*[a-z0-9_])['"]""" % "|".join(MY_NS))
    for p in SCRIPTS:
        keys |= set(lit.findall(p.read_text(encoding="utf-8")))
    return {k for k in keys if k.split(".")[0] in MY_NS}


def test_all_used_keys_are_defined():
    defined = set(_all_keys("en"))
    used = _used_keys() | set(DYNAMIC_KEYS)
    assert used, "no i18n keys found - scan regex broken"
    missing = sorted(used - defined)
    assert not missing, missing


def test_no_unused_keys():
    defined = set(_all_keys("en"))
    used = _used_keys() | set(DYNAMIC_KEYS)
    assert sorted(defined - used) == []


def test_user_data_is_escaped_in_scripts():
    """Every script that builds HTML must go through App.escape (CV text is untrusted)."""
    for p in SCRIPTS:
        text = p.read_text(encoding="utf-8")
        assert "App.escape" in text, p.name
        assert "eval(" not in text and "document.write" not in text
