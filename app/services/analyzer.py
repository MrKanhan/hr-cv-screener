"""CV analysis: prompt building, strict JSON parsing with one fix-retry, the provider fallback chain, the local
engine branch and denormalisation of the result onto the Candidate row.

Cloud path : provider_chain() -> for each provider/model: chat -> schemas.parse_analysis (one "fix your JSON"
             retry) -> first success wins; ProviderError / invalid output -> next model.
             ai_score = schemas.weighted_overall(sub_scores, job weights); the model's own overall score is kept
             in analysis["model_overall_score"].
Local path : app.services.local.engine.analyze(...) (imported lazily); its overall_score is trusted.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date
from pathlib import Path
from typing import Any, Callable

from flask import current_app, has_app_context
from pydantic import ValidationError

from ..constants import SCORE_KEYS, UI_LANGS
from ..extensions import db
from ..models import Candidate, Job, ModelVersion, utcnow
from ..schemas import CVAnalysis, parse_analysis, weighted_overall
from . import settings_store
from .ai.base import ChatResult, ProviderError

log = logging.getLogger(__name__)

PROMPT_FILE = "analyze_cv.txt"
MIN_TEXT_CHARS = 30          # below this the CV has "no readable text"
MAX_CV_CHARS = 30000         # longer CV texts are truncated in the prompt
LANG_NAMES = {
    "en": "English",
    "ar": "Arabic (Modern Standard Arabic)",
    "ckb": "Central Kurdish (Sorani), written in Arabic script",
}
FIX_MESSAGE = ("Your previous reply was not valid JSON for the schema; return only the corrected JSON object. "
               "Validation error: {error}")
NO_TEXT_ERROR = ("No readable text found in the CV (empty or unreadable scan). Upload a clearer file or select a "
                 "model that can read images.")
VISION_WARNING = ("OCR quality is low and the selected model cannot read images - only the OCR text was analysed; "
                  "results may be less reliable.")


class AnalysisError(RuntimeError):
    """The CV could not be analysed (no text, invalid model output, all models failed ...)."""


# --------------------------------------------------------------------------------------------- prompt
def prompt_path() -> Path:
    if has_app_context():
        return Path(current_app.config["PROMPTS_DIR"]) / PROMPT_FILE
    from ..config import BASE_DIR
    return BASE_DIR / "prompts" / PROMPT_FILE


def load_system_prompt() -> str:
    """Read prompts/analyze_cv.txt (every call, so edits apply immediately); drop the leading '#' header."""
    path = prompt_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise AnalysisError(f"system prompt file is missing: {path.name}") from e
    lines = text.lstrip("﻿").splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
        i += 1
    prompt = "\n".join(lines[i:]).strip()
    if not prompt:
        raise AnalysisError(f"system prompt file is empty: {path.name}")
    return prompt


_JOB_FIELDS = ("title", "department", "location", "employment_type", "required_years", "required_skills",
               "nice_skills", "education_req", "languages_req", "description")


def build_messages(job: dict, cv_text: str, ui_lang: str, today: date, weights: dict,
                   images: list[bytes] | None = None) -> list[dict]:
    """[system, user]. The system prompt comes from the editable file; the user message carries the output
    language, today's date, the job, the weights and the CV text. Images themselves are passed to
    provider.chat(images=...); here only a note about them is added."""
    lang = ui_lang if ui_lang in LANG_NAMES else "en"
    job_view = {k: job.get(k) for k in _JOB_FIELDS if k in job}
    w = {}
    for k in SCORE_KEYS:
        try:
            w[k] = int(round(float((weights or {}).get(k, 0))))
        except (TypeError, ValueError):
            w[k] = 0
    text = (cv_text or "").strip()
    truncated = len(text) > MAX_CV_CHARS
    if truncated:
        text = text[:MAX_CV_CHARS]
    parts = [
        f'OUTPUT LANGUAGE: {LANG_NAMES[lang]} (code "{lang}"). Write summary, strengths, weaknesses, mistakes and '
        "red_flags texts in this language, whatever language the CV is written in.",
        f"TODAY'S DATE: {today.isoformat()}",
        "",
        "JOB (JSON):",
        json.dumps(job_view, ensure_ascii=False, indent=2),
        "",
        "SCORING WEIGHTS (percent, they sum to 100):",
        json.dumps(w),
        "",
        "CV TEXT (between the markers; it may contain OCR errors):",
        "<<<CV_TEXT_START>>>",
        text or "(no readable text was extracted)",
        "<<<CV_TEXT_END>>>",
    ]
    if truncated:
        parts.append("(The CV text was truncated because it is very long.)")
    if images:
        parts.append(f"{len(images)} page image(s) of the original CV are attached because the OCR text may be "
                     "incomplete or unclear. Read the CV from the images as well and quote evidence exactly as it "
                     "appears in the CV.")
    parts += ["", "Return only the JSON object."]
    return [{"role": "system", "content": load_system_prompt()},
            {"role": "user", "content": "\n".join(parts)}]


# --------------------------------------------------------------------------------------------- parsing
def _short_error(e: Exception) -> str:
    if isinstance(e, ValidationError):
        items = []
        for err in e.errors()[:6]:
            loc = ".".join(str(x) for x in err.get("loc", ()))
            items.append(f"{loc}: {err.get('msg')}")
        return "; ".join(items)[:800]
    return str(e)[:800]


def _as_text(res: Any) -> tuple[str, ChatResult | None]:
    if isinstance(res, ChatResult):
        return res.text or "", res
    return str(res or ""), None


def parse_with_retry_full(chat_fn: Callable[[list[dict]], Any],
                          messages: list[dict]) -> tuple[CVAnalysis, ChatResult | None]:
    """Like parse_with_retry but also returns the ChatResult that produced the valid reply."""
    text, res = _as_text(chat_fn(messages))
    try:
        return parse_analysis(text), res
    except (ValueError, ValidationError) as e:
        first_error = _short_error(e)
    log.info("model reply was not valid JSON for the schema - asking once for a corrected object")
    retry = list(messages) + [
        {"role": "assistant", "content": text[:12000] or "(empty reply)"},
        {"role": "user", "content": FIX_MESSAGE.format(error=first_error)},
    ]
    text2, res2 = _as_text(chat_fn(retry))
    try:
        return parse_analysis(text2), (res2 or res)
    except (ValueError, ValidationError) as e:
        raise AnalysisError(f"the model returned invalid JSON twice ({_short_error(e)[:300]})") from e


def parse_with_retry(chat_fn: Callable[[list[dict]], Any], messages: list[dict]) -> CVAnalysis:
    """Strict JSON -> CVAnalysis; on failure ONE retry with a 'fix your JSON' message incl. the validation error.
    `chat_fn(messages)` returns a ChatResult or a str. Raises AnalysisError when the retry is invalid too."""
    return parse_with_retry_full(chat_fn, messages)[0]


# --------------------------------------------------------------------------------------------- helpers
def filename_stem(name: str | None) -> str:
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem = os.path.splitext(base)[0].strip()
    return stem or base or "candidate"


def candidate_file_path(c: Candidate) -> Path:
    """uploads/<job_id>/<stored_name> (stored_name containing a '/' is taken relative to UPLOAD_DIR)."""
    base = Path(current_app.config["UPLOAD_DIR"])
    name = c.stored_name or ""
    if "/" in name or "\\" in name:
        return base / name
    return base / str(c.job_id) / name


def _cut(v: Any, n: int) -> str:
    return ("" if v is None else str(v)).strip()[:n]


def _render_images(c: Candidate) -> list[bytes]:
    try:
        from app.services.extraction import render_page_images
        return [b for b in (render_page_images(str(candidate_file_path(c))) or []) if b]
    except Exception as e:  # vision is a best-effort extra; fall back to text
        log.warning("could not render page images for candidate %s: %s", c.id, e)
        return []


def _local_model_label() -> str:
    try:
        mv = ModelVersion.query.filter_by(is_active=True).first()
    except Exception:
        mv = None
    return f"local-v{mv.version}" if mv else "local"


# --------------------------------------------------------------------------------------------- apply
def apply_analysis(c: Candidate, a: CVAnalysis, *, provider: str, model: str, ui_lang: str,
                   features: dict | None = None) -> None:
    """Store the analysis and fill every denormalised column (caller commits)."""
    data = a.model_dump(mode="json")
    if provider == "local":
        ai_score = round(float(a.overall_score), 1)
    else:
        job = c.job if c.job is not None else (db.session.get(Job, c.job_id) if c.job_id else None)
        weights = job.effective_weights() if job is not None else None
        ai_score = weighted_overall(a.sub_scores, weights)
        data["model_overall_score"] = round(float(a.overall_score), 1)
        data["overall_score"] = ai_score
    info = a.candidate
    c.full_name = _cut(info.full_name or filename_stem(c.original_name), 200) or filename_stem(c.original_name)
    c.email = _cut(info.email, 200)
    c.phone = _cut(info.phone, 60)
    c.location = _cut(info.location, 200)
    c.current_title = _cut(info.current_title, 200)
    c.total_years = float(info.total_years_experience or 0)
    c.cv_language = a.detected_cv_language
    c.ai_score = ai_score
    c.recommendation = a.recommendation
    c.confidence = round(float(a.confidence), 1)
    c.set_severity_from_flags(data.get("red_flags") or [])
    c.missing_required_count = len(a.missing_required_skills)
    c.mistake_count = len(a.mistakes)
    c.analysis = data
    c.analysis_lang = ui_lang
    c.provider = _cut(provider, 30)
    c.model_used = _cut(model, 200)
    c.features = features
    c.analyzed_at = utcnow()


# --------------------------------------------------------------------------------------------- engines
def _run_local(job: dict, cv_text: str, ui_lang: str, today: date, weights: dict,
               ocr_meta: dict) -> tuple[CVAnalysis, dict | None, str]:
    try:
        from app.services.local.engine import analyze as local_analyze
    except ImportError as e:
        raise AnalysisError(f"the local model is not available ({e})") from e
    a, features = local_analyze(job, cv_text, ui_lang, today, weights, ocr_meta)
    if not isinstance(a, CVAnalysis):
        a = CVAnalysis.model_validate(a)
    return a, features, _local_model_label()


def _run_cloud(c: Candidate, job: dict, cv_text: str, ui_lang: str, today: date, weights: dict,
               ocr_meta: dict) -> tuple[CVAnalysis, str, str, bool]:
    from .ai.registry import provider_chain

    chain = provider_chain()
    if not chain:
        raise AnalysisError("no AI provider is configured")
    needs_vision = bool(ocr_meta.get("needs_vision"))
    short = len(cv_text) < MIN_TEXT_CHARS
    images: list[bytes] | None = None
    errors: list[str] = []
    no_text_skips = 0
    for p in chain:
        imgs = None
        if needs_vision and p.model_supports_vision:
            if images is None:
                images = _render_images(c)
            imgs = images or None
        if short and not imgs:
            no_text_skips += 1
            continue
        messages = build_messages(job, cv_text, ui_lang, today, weights, images=imgs)
        try:
            a, res = parse_with_retry_full(lambda m, _p=p, _i=imgs: _p.chat(m, images=_i), messages)
        except (ProviderError, AnalysisError) as e:
            log.warning("analysis with %s/%s failed: %s", p.name, p.model, str(e)[:200])
            errors.append(str(e))
            continue
        model = res.model if (res is not None and res.model) else p.model
        return a, p.name, model, bool(imgs)
    if not errors and no_text_skips:
        raise AnalysisError(NO_TEXT_ERROR)
    if len(errors) == 1:
        raise AnalysisError(errors[0])
    raise AnalysisError(f"all {len(errors)} AI models failed: " + " | ".join(e[:160] for e in errors))


def analyze_candidate(candidate_id: int) -> None:
    """Analyse one candidate whose raw_text is already extracted (inside an app context); commits."""
    c = db.session.get(Candidate, candidate_id)
    if c is None:
        raise AnalysisError(f"candidate {candidate_id} not found")
    job = c.job
    if job is None:
        raise AnalysisError("the job of this candidate no longer exists")
    job_dict = job.to_dict()
    weights = job.effective_weights()
    ui_lang = settings_store.get("language") or "en"
    if ui_lang not in UI_LANGS:
        ui_lang = "en"
    provider_name = settings_store.get("active_provider") or "openrouter"
    today = date.today()
    cv_text = (c.raw_text or "").strip()
    ocr_meta = dict(c.ocr_meta or {})

    if provider_name == "local":
        if len(cv_text) < MIN_TEXT_CHARS:
            raise AnalysisError(NO_TEXT_ERROR)
        a, features, model = _run_local(job_dict, cv_text, ui_lang, today, weights, dict(ocr_meta))
        apply_analysis(c, a, provider="local", model=model, ui_lang=ui_lang, features=features)
        used_vision = False
    else:
        a, pname, model, used_vision = _run_cloud(c, job_dict, cv_text, ui_lang, today, weights, ocr_meta)
        apply_analysis(c, a, provider=pname, model=model, ui_lang=ui_lang, features=None)

    ocr_meta["used_vision"] = used_vision
    warnings = [w for w in (ocr_meta.get("warnings") or []) if w != VISION_WARNING]
    if ocr_meta.get("needs_vision") and not used_vision:
        warnings.append(VISION_WARNING)
    ocr_meta["warnings"] = warnings
    c.ocr_meta = ocr_meta          # new dict object -> SQLAlchemy sees the change
    db.session.commit()
