"""i18n integrity: identical key sets, every key used by templates/JS exists, Sorani/Arabic quality guards."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.constants import (EDUCATION_LEVELS, EMPLOYMENT_TYPES, MISTAKE_TYPES, RECOMMENDATIONS, RED_FLAG_CATEGORIES,
                           UI_LANGS)

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
I18N = APP / "static" / "i18n"
LANGS = ("en", "ar", "ckb")

# namespaces that exist in the dictionary; string literals starting with one of these are treated as key references
NAMESPACES = ("common", "nav", "auth", "dash", "jobs", "dt", "rec", "sev", "status", "hr", "flag", "mistake",
              "activity", "err", "edu", "emp", "job", "upload", "lb", "cand", "cmp", "settings", "prov", "ocr",
              "local", "users", "privacy")
ARABIC_SCRIPT = re.compile(r"[\u0600-\u06FF]")
PARAM = re.compile(r"\{(\w+)\}")


def load(lang: str) -> dict:
    return json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def dicts() -> dict:
    return {lang: load(lang) for lang in LANGS}


def source_files(pattern: str):
    for f in sorted(APP.glob(pattern)):
        if "vendor" in f.parts or not f.is_file():
            continue
        yield f


TEMPLATE_ATTR = re.compile(r'data-i18n(?:-placeholder|-title|-aria-label)?=\\?["\']([A-Za-z0-9_.]+)\\?["\']')
APP_T = re.compile(r"""App\.(?:t|tk)\(\s*['"]([A-Za-z0-9_.]+)['"]\s*[,)]""")
# 'ns.some_key' string literals in JS (toast/confirm/emptyState arguments are translated through App.tk)
JS_LITERAL = re.compile(r"""['"]((?:%s)\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)['"]""" % "|".join(NAMESPACES))


def used_keys() -> dict[str, set[str]]:
    """key -> set of files using it (templates with Jinja expressions inside the key are skipped)."""
    found: dict[str, set[str]] = {}

    def add(key: str, f: Path):
        if key.endswith(".") or "{" in key:
            return
        found.setdefault(key, set()).add(str(f.relative_to(APP)))

    for f in source_files("templates/**/*.html"):
        text = f.read_text(encoding="utf-8")
        for m in TEMPLATE_ATTR.finditer(text):
            add(m.group(1), f)
    for f in source_files("static/js/**/*.js"):
        text = f.read_text(encoding="utf-8")
        for m in TEMPLATE_ATTR.finditer(text):
            add(m.group(1), f)
        for m in APP_T.finditer(text):
            add(m.group(1), f)
        for m in JS_LITERAL.finditer(text):
            add(m.group(1), f)
    return found


def test_runtime_files_exist_and_have_identical_keys(dicts):
    for lang in LANGS:
        assert (I18N / f"{lang}.json").is_file(), lang
        assert dicts[lang], f"{lang}.json is empty"
    en = set(dicts["en"])
    for lang in ("ar", "ckb"):
        missing = sorted(en - set(dicts[lang]))
        extra = sorted(set(dicts[lang]) - en)
        assert not missing and not extra, f"{lang}: missing {missing[:10]} extra {extra[:10]}"


def test_no_empty_translations(dicts):
    for lang in LANGS:
        empty = [k for k, v in dicts[lang].items() if not isinstance(v, str) or not v.strip()]
        assert not empty, f"{lang}: empty values {empty[:10]}"


def test_placeholders_match_across_languages(dicts):
    bad = []
    for key, en_val in dicts["en"].items():
        want = set(PARAM.findall(en_val))
        for lang in ("ar", "ckb"):
            if set(PARAM.findall(dicts[lang][key])) != want:
                bad.append((key, lang))
    assert not bad, f"placeholder mismatch: {bad[:10]}"


def test_every_used_key_exists_in_english(dicts):
    missing = {k: sorted(v) for k, v in used_keys().items() if k not in dicts["en"]}
    assert not missing, f"keys used in templates/JS but missing from en.json: {missing}"


def test_shell_pages_use_only_existing_keys(dicts):
    """Stricter version for the ui-shell files (these must always pass, even when other pages are mid-way)."""
    mine = ("templates/base.html", "templates/_macros.html", "templates/dashboard.html", "templates/auth/login.html",
            "templates/jobs/list.html", "templates/jobs/form.html", "templates/errors/", "static/js/app.js",
            "static/js/pages/dashboard.js", "static/js/pages/jobs_list.js", "static/js/pages/job_form.js",
            "static/js/pages/login.js")
    missing = {k: sorted(v) for k, v in used_keys().items()
               if k not in dicts["en"] and any(s.replace("\\", "/").startswith(m) for s in v for m in mine)}
    assert not missing, missing


def test_enum_and_dynamic_key_families_exist(dicts):
    en = dicts["en"]
    families = {
        "rec": RECOMMENDATIONS, "sev": ("none", "low", "medium", "high"),
        "status": ("queued", "extracting", "analyzing", "done", "failed"),
        "hr": ("new", "shortlisted", "rejected", "hired"), "flag": RED_FLAG_CATEGORIES,
        "mistake": MISTAKE_TYPES, "edu": EDUCATION_LEVELS, "emp": EMPLOYMENT_TYPES,
        "activity": ("job_created", "job_updated", "job_deleted", "job_archived", "job_purged", "cv_uploaded",
                     "cv_done", "cv_failed", "shortlisted", "rejected", "hired", "score_adjusted",
                     "candidate_deleted", "model_retrained", "model_activated", "settings_changed"),
        "common": ("role_admin", "role_hr"),
        "jobs": tuple(f"w_{k}" for k in ("skills", "experience", "education", "languages", "cv_quality")),
        "dt": ("search", "lengthMenu", "info", "infoEmpty", "infoFiltered", "zeroRecords", "emptyTable",
               "loadingRecords", "first", "last", "next", "previous"),
    }
    missing = [f"{ns}.{k}" for ns, keys in families.items() for k in keys if f"{ns}.{k}" not in en]
    assert not missing, missing


def test_kurdish_and_arabic_use_arabic_script(dicts):
    for lang in ("ar", "ckb"):
        for key, value in dicts[lang].items():
            if key.startswith("nav."):
                assert ARABIC_SCRIPT.search(value), f"{lang} {key} has no Arabic-script characters: {value!r}"


def test_sorani_specific_letters_present(dicts):
    blob = " ".join(dicts["ckb"].values())
    for ch in "ڕڵۆێە":
        assert ch in blob, f"Sorani letter {ch} never used in ckb.json"
    # Central Kurdish must not fall back to the Arabic-only forms of its own signature words
    assert dicts["ckb"]["nav.jobs"] == "کارەکان"
    assert dicts["ckb"]["nav.settings"] == "ڕێکخستنەکان"


def test_ui_langs_constant_matches_files():
    assert tuple(UI_LANGS) == LANGS


def test_no_cdn_urls_in_templates():
    external = re.compile(r"""(?:src|href)\s*=\s*["']\s*(?:https?:)?//""", re.I)
    for f in source_files("templates/**/*.html"):
        for m in external.finditer(f.read_text(encoding="utf-8")):
            line = f.read_text(encoding="utf-8")[: m.start()].count("\n") + 1
            raise AssertionError(f"external URL in {f.relative_to(APP)}:{line}: {m.group(0)}")
    # stylesheet @import of remote css
    for f in source_files("static/css/**/*.css"):
        assert "@import url(http" not in f.read_text(encoding="utf-8"), f
