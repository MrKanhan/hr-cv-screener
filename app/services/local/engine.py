"""Local (offline) analysis engine: rule checker + multilingual embeddings + trained ranker -> CVAnalysis.

analyze(job, cv_text, ui_lang, today, weights, ocr_meta) -> (CVAnalysis, features)

* overall_score comes from the trained regressor of the ACTIVE model version (clipped 0-100). The analyzer trusts it.
* recommendation: ranker.decide_recommendation() - the score band (80 / 65 / 45) unless the classifier is very
  confident (p >= 0.85) about the neighbouring band and the score is within 5 points of that band's boundary.
* sub_scores are the heuristic sub-scores of features.py; texts are templates (texts.py) in the UI language;
  mistakes / red flags come from the rule checker rendered by messages.to_schema().
* confidence (0-100) drops for short texts, low OCR confidence, OCR of Sorani without a ckb model, few parsed dates.
* Optional: when the setting local_use_ollama is on and Ollama answers, the selected Ollama model rewrites the summary
  and the interview questions (never the scores). Output that mentions a protected attribute is discarded.
The detected CV language is informational only (it is not a feature).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date

from flask import has_app_context

from ...schemas import CandidateInfo, CVAnalysis, SubScores
from . import texts as T
from .checker import run_checks
from .dates import fold, prepare_lines
from .embeddings import get_embedder
from .features import FEATURE_VERSION, _title_parts, compute
from .lexicon import EDU_RANK, canonical_language, find_city
from .messages import to_schema
from .ranker import rec_from_score
from .versions import load_active_ranker

log = logging.getLogger(__name__)

SHORT_TEXT_WORDS = 120

# ------------------------------------------------------------------------------------------------ language
_LATIN_RE = re.compile(r"[A-Za-z]")
_ARABIC_RE = re.compile(r"[؀-ۿ]")
_CKB_RE = re.compile(r"[ڕڵۆێەڤ]")


def detect_cv_language(text: str) -> str:
    """en / ar / ckb / mixed by script share and Kurdish-specific letters (informational only, never a feature)."""
    lat = len(_LATIN_RE.findall(text or ""))
    ara = len(_ARABIC_RE.findall(text or ""))
    tot = lat + ara
    if not tot:
        return "en"
    if ara / tot >= 0.6:
        ckb = len(_CKB_RE.findall(text))
        return "ckb" if ckb / ara >= 0.02 else "ar"
    if lat / tot >= 0.75:
        return "en"
    return "mixed"


# ------------------------------------------------------------------------------------------------ candidate info
_NOT_NAME_RE = re.compile(fold(
    r"curriculum\s+vitae|r[eé]sum[eé]|(?<![a-z])cv(?![a-z])|السيرة\s+الذاتية|سيرة\s+ذاتية|ژیاننامە|سیڤی"))
_LOCATION_LABEL_RE = re.compile(fold(
    r"^\s*(?:location|address|city|residence|based\s+in|العنوان|السكن|مكان\s+الإقامة|الإقامة|المدينة|محل\s+الإقامة"
    r"|ناونیشان|شوێنی\s+نیشتەجێبوون|نیشتەجێ|شار)\s*[:\-]"))
_ORG_RE = re.compile(fold(
    r"(?<![a-z])(?:company|co\.|ltd|llc|inc|group|bank|hospital|university|school|foundation|organization"
    r"|organisation|agency|office|factory|studio|hotel|restaurant|pharmacy|solutions|services)(?![a-z])"
    r"|شركة|مصرف|بنك|مستشفى|مؤسسة|منظمة|جامعة|مدرسة|مكتب|معمل|وكالة|فندق|مطعم|صيدلية|مجموعة"
    r"|کۆمپانیا|بانک|نەخۆشخانە|ڕێکخراو|دەزگا|زانکۆ|قوتابخانە|نووسینگە|کارگە|ئاژانس|هوتێل|گرووپ|دەرمانخانە"))


def _guess_name(lines) -> str:
    seen = 0
    for ln in lines:
        if ln.blank:
            continue
        seen += 1
        if seen > 6 or ln.section != "header":
            break
        t = ln.text.strip(" |-•*·")
        if ln.heading or ln.contact or ln.protected or not t:
            continue
        if any(ch.isdigit() for ch in t) or ":" in t or "@" in t or len(t) > 60:
            continue
        if _NOT_NAME_RE.search(fold(t)):
            continue
        words = t.split()
        if not 2 <= len(words) <= 5:
            continue
        chars = [c for c in t if not c.isspace()]
        if sum(c.isalpha() or c in ".'-" for c in chars) < 0.9 * len(chars):
            continue
        return t
    return ""


def _guess_location(lines) -> str:
    head = [ln for ln in lines if not ln.blank and not ln.protected][:12]
    for ln in head:
        if _LOCATION_LABEL_RE.match(ln.norm):
            val = ln.text.split(":", 1)[-1].strip(" -|")
            if val and find_city(fold(val)):
                return val[:120]
    for ln in head:
        if ln.section not in ("header", "contact"):
            continue
        for seg in re.split(r"[|•·]", ln.text):
            seg = seg.strip()
            if seg and "@" not in seg and len(seg) <= 80 and find_city(fold(seg)):
                if sum(ch.isdigit() for ch in seg) >= 5:
                    continue
                return seg
    return ""


def _current_title(report, today: date) -> str:
    if not report.work_ranges:
        return ""
    latest = max(report.work_ranges, key=lambda r: ((r.end or today), r.start))
    parts = _title_parts(latest.title_hint or "")      # same split as the role-relevance features
    if not parts:
        return ""
    for p in parts:
        if not _ORG_RE.search(fold(p)):
            return re.sub(r"\s*\([^)]*\)?\s*$", "", p).strip()[:200] or p[:200]
    return parts[0][:200]


def candidate_info(cv_text: str, report, today: date) -> CandidateInfo:
    lines = prepare_lines(cv_text or "")
    return CandidateInfo(
        full_name=_guess_name(lines),
        email=(report.emails or [""])[0],
        phone=(report.phones or [""])[0],
        location=_guess_location(lines),
        current_title=_current_title(report, today),
        total_years_experience=float(report.computed_years or 0.0),
    )


# ------------------------------------------------------------------------------------------------ texts
def _strengths(fr, job: dict, lang: str) -> list[str]:
    f = fr.features
    out: list[str] = []
    m = int(f["job_n_req_skills"])
    if m:
        n = len(fr.matched_skills)
        if n == m:
            out.append(T.strength("all_req_skills", lang, m=m))
        elif n / m >= 0.5:
            out.append(T.strength("req_skills", lang, n=n, m=m, skills=T.join(fr.matched_skills, lang)))
    req_y = f["job_required_years"]
    yc = f["years_computed"]
    if yc > 0 and req_y > 0 and yc >= req_y:
        out.append(T.strength("experience_meets", lang, years=T.fmt_years(yc, lang), req=T.fmt_years(req_y, lang)))
    elif yc >= 1 and req_y <= 0:
        out.append(T.strength("experience_years", lang, years=T.fmt_years(yc, lang)))
    if f["n_work_ranges"] > 0 and f["sim_title_roles_wavg"] >= 0.62:
        out.append(T.strength("relevant_roles", lang))
    if f["job_edu_req_rank"] > 0 and f["edu_meets"] and fr.edu_level:
        out.append(T.strength("education_meets", lang, level=T.edu_label(fr.edu_level, lang)))
    langs_req = [str(x) for x in job.get("languages_req") or [] if str(x).strip()]
    if langs_req and not fr.langs_missing:
        out.append(T.strength("languages_all", lang, langs=T.join(
            [T.language_label(x, canonical_language(x), lang) for x in langs_req], lang)))
    if fr.nice_matched:
        out.append(T.strength("nice_skills", lang, skills=T.join(fr.nice_matched, lang)))
    if f["n_red_flags"] == 0:
        out.append(T.strength("no_flags", lang))
    if all(f[f"section_{k}"] for k in ("experience", "education", "skills", "languages", "contact")):
        out.append(T.strength("structure_good", lang))
    if f["has_email"] and f["has_phone"] and not (f["n_email_invalid"] or f["n_phone_invalid"] or f["n_missing_contact"]):
        out.append(T.strength("contact_ok", lang))
    if f["n_mistakes"] == 0:
        out.append(T.strength("clean_writing", lang))
    if f["n_work_ranges"] >= 1:
        out.append(T.strength("dated_roles", lang, n=int(f["n_work_ranges"])))
    return out[:5]


def _weaknesses(fr, job: dict, lang: str) -> list[str]:
    f = fr.features
    out: list[str] = []
    if fr.missing_skills:
        out.append(T.weakness("missing_req", lang, skills=T.join(fr.missing_skills, lang)))
    if fr.listed_only:
        out.append(T.weakness("skills_not_evidenced", lang, skills=T.join(fr.listed_only, lang)))
    req_y = f["job_required_years"]
    yc = f["years_computed"]
    if f["n_work_ranges"] == 0:
        out.append(T.weakness("no_dated_experience", lang))
    elif req_y > 0 and yc < req_y:
        out.append(T.weakness("experience_short", lang, years=T.fmt_years(yc, lang), req=T.fmt_years(req_y, lang)))
    if f["claim_excess"] >= 2:
        out.append(T.weakness("claim_excess", lang, claimed=T.fmt_years(f["years_claimed"], lang),
                              computed=T.fmt_years(yc, lang)))
    if f["n_work_ranges"] > 0 and f["sim_title_roles_wavg"] < 0.4:
        out.append(T.weakness("weak_relevance", lang))
    req_edu = str(job.get("education_req") or "any")
    if EDU_RANK.get(req_edu, 0) > 0 and not f["edu_meets"]:
        if fr.edu_level:
            out.append(T.weakness("education_below", lang, level=T.edu_label(fr.edu_level, lang),
                                  req=T.edu_label(req_edu, lang)))
        else:
            out.append(T.weakness("education_missing", lang, req=T.edu_label(req_edu, lang)))
    if fr.langs_missing:
        out.append(T.weakness("languages_missing", lang, langs=T.join(
            [T.language_label(x, canonical_language(x), lang) for x in fr.langs_missing], lang)))
    if f["n_red_flags"] > 0:
        out.append(T.weakness("red_flags", lang, n=int(f["n_red_flags"])))
    n_mis = int(f["n_mistakes"] - f["n_missing_section"])
    if n_mis > 0:
        out.append(T.weakness("mistakes", lang, n=n_mis))
    missing_secs = [k for k in ("experience", "education", "skills", "languages") if not f[f"section_{k}"]]
    if missing_secs:
        out.append(T.weakness("missing_sections", lang, sections=T.join(
            [T.section_label(k, lang) for k in missing_secs], lang)))
    if f["word_count"] < SHORT_TEXT_WORDS:
        out.append(T.weakness("short_cv", lang))
    # minor but real gaps, only when fewer than 3 points were found (never invented)
    if len(out) < 3 and fr.nice_missing:
        out.append(T.weakness("nice_missing", lang, skills=T.join(fr.nice_missing, lang)))
    if len(out) < 3 and not f["section_summary"]:
        out.append(T.weakness("no_summary", lang))
    if len(out) < 3 and not (f["section_projects"] or f["section_certifications"]):
        out.append(T.weakness("no_extras", lang))
    return out[:5]


def _summary(info: CandidateInfo, fr, score: float, rec: str, n_flags: int, lang: str) -> str:
    f = fr.features
    name = info.full_name
    parts = []
    if f["years_computed"] > 0:
        key = "exp_title" if info.current_title else "exp"
        parts.append(T.summary_part(key, lang, who=T.who(name, lang), years=T.fmt_years(f["years_computed"], lang),
                                    title=info.current_title))
    else:
        parts.append(T.summary_part("no_exp", lang))
    m = int(f["job_n_req_skills"])
    if m:
        parts.append(T.summary_part("fit", lang, n=len(fr.matched_skills), m=m, score=f"{score:.0f}",
                                    rec=T.rec_label(rec, lang)))
    else:
        parts.append(T.summary_part("fit_noskills", lang, score=f"{score:.0f}", rec=T.rec_label(rec, lang)))
    parts.append(T.summary_part("flags", lang, n=n_flags) if n_flags else T.summary_part("no_flags", lang))
    return " ".join(parts)


def _confidence(fr, report, ocr_meta: dict, pred: dict) -> float:
    f = fr.features
    c = 90.0
    wc = f["word_count"]
    if wc < 80:
        c -= 35
    elif wc < 150:
        c -= 20
    elif wc < 300:
        c -= 8
    method = str(ocr_meta.get("method") or "")
    if method in ("ocr", "mixed"):
        c -= 5
        conf = ocr_meta.get("confidence")
        try:
            conf = float(conf) if conf is not None else None
        except (TypeError, ValueError):
            conf = None
        if conf is not None:
            c -= 25 if conf < 50 else 15 if conf < 65 else 7 if conf < 80 else 0
        if "sorani_ocr_without_ckb_model" in (ocr_meta.get("warnings") or []):
            c -= 10
        if ocr_meta.get("needs_vision"):
            c -= 5
    if f["n_work_ranges"] == 0:
        c -= 15
    elif f["n_work_ranges"] + f["n_education_ranges"] <= 1:
        c -= 5
    if pred.get("classifier_rec") and pred["classifier_rec"] != rec_from_score(pred["score"]):
        c -= 5
    return float(max(5.0, min(99.0, c)))


# ------------------------------------------------------------------------------------------------ ollama
_PROTECTED_WORDS_RE = re.compile(fold(
    r"(?<![a-z])(?:age|aged|years\s+old|gender|male|female|married|single|marital|religio\w*|muslim|christian"
    r"|ethnic\w*|nationality|citizen\w*|disab\w*|photo)(?![a-z])"
    r"|العمر|عمره|الجنس|الجنسية|متزوج|أعزب|عزباء|الديانة|القومية|إعاقة|(?<!\w)(?:ذكر|أنثى|صورة|صورته)(?!\w)"
    r"|تەمەن|ڕەگەز|خێزاندار|سەڵت|ئایین|نەتەوە|کەمئەندام|(?<!\w)وێنە(?!\w)"))


def _settings() -> dict:
    if not has_app_context():
        return {}
    try:
        from ..settings_store import get_all
        return get_all()
    except Exception:  # settings table missing (scripts) - Ollama stays off
        return {}


def _maybe_ollama(a: CVAnalysis, job: dict, cv_text: str, lang: str) -> bool:
    """Let a local Ollama model word the summary + interview questions. Returns True when applied."""
    s = _settings()
    if not s.get("local_use_ollama") or not (s.get("local_ollama_model") or "").strip():
        return False
    from . import ollama
    url, model = s.get("local_ollama_url"), s["local_ollama_model"].strip()
    ok, _models = ollama.available(url)
    if not ok:
        return False
    lang_name = {"en": "English", "ar": "Modern Standard Arabic",
                 "ckb": "Central Kurdish (Sorani) in Arabic script"}[lang]
    flags = [{"category": f.category, "detail": f.detail, "evidence": f.evidence_quote} for f in a.red_flags]
    prompt = (
        f"You help an HR team. Write in {lang_name}. Never mention or infer age, gender, marital status, religion, "
        "ethnicity, nationality, photo or disability. Do not change any score.\n"
        f"Job title: {job.get('title', '')}\nRequired skills: {', '.join(job.get('required_skills') or [])}\n"
        f"Local model score: {a.overall_score:.0f}/100, recommendation: {a.recommendation}\n"
        f"Matched skills: {', '.join(a.matched_skills)}\nMissing skills: {', '.join(a.missing_required_skills)}\n"
        f"Strengths: {' | '.join(a.strengths)}\nWeaknesses: {' | '.join(a.weaknesses)}\n"
        f"Possible inconsistencies: {json.dumps(flags, ensure_ascii=False)}\n"
        f"CV text (may contain OCR errors):\n{(cv_text or '')[:5000]}\n\n"
        'Return JSON: {"summary": "2-3 sentences", "questions": ["one neutral interview question per '
        'inconsistency, same order"]}'
    )
    try:
        raw = ollama.generate(url, model, prompt, timeout=60, json_format=True)
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception as e:  # optional feature: never fail the analysis
        log.info("Ollama text generation skipped: %s", e)
        return False
    applied = False
    summary = str(data.get("summary") or "").strip()
    if summary and len(summary) <= 1500 and not _PROTECTED_WORDS_RE.search(fold(summary)):
        a.summary = summary
        applied = True
    qs = data.get("questions")
    if isinstance(qs, list) and len(qs) == len(a.red_flags):
        for fl, q in zip(a.red_flags, qs):
            q = str(q or "").strip()
            if q and len(q) <= 400 and not _PROTECTED_WORDS_RE.search(fold(q)):
                fl.suggested_interview_question = q
                applied = True
    return applied


# ------------------------------------------------------------------------------------------------ entry point
def analyze(job: dict, cv_text: str, ui_lang: str, today: date | None, weights: dict | None,
            ocr_meta: dict | None = None) -> tuple[CVAnalysis, dict]:
    lang = T.lang_of(ui_lang)
    today = today or date.today()
    ocr_meta = dict(ocr_meta or {})
    job2 = dict(job or {})
    if weights:
        job2["weights"] = dict(weights)
    visual = str(ocr_meta.get("method") or "") in ("ocr", "mixed")

    ranker, version = load_active_ranker()          # LocalModelUnavailable when missing / incompatible
    embedder = get_embedder()
    report = run_checks(cv_text or "", job2, today, visual_order=visual)
    fr = compute(job2, cv_text or "", report, embedder, today)
    pred = ranker.predict_one(fr.features)
    score, rec = pred["score"], pred["recommendation"]

    f = fr.features
    sub = SubScores(skills=f["sub_skills"], experience=f["sub_experience"], education=f["sub_education"],
                    languages=f["sub_languages"], cv_quality=f["sub_cv_quality"])
    mistakes, red_flags = to_schema(report, lang)
    info = candidate_info(cv_text, report, today)
    a = CVAnalysis(
        candidate=info,
        detected_cv_language=detect_cv_language(cv_text or ""),
        overall_score=score,
        sub_scores=sub,
        matched_skills=fr.matched_skills,
        missing_required_skills=fr.missing_skills,
        strengths=_strengths(fr, job2, lang),
        weaknesses=_weaknesses(fr, job2, lang),
        mistakes=mistakes,
        red_flags=red_flags,
        summary=_summary(info, fr, score, rec, len(red_flags), lang),
        recommendation=rec,
        confidence=_confidence(fr, report, ocr_meta, pred),
    )
    try:
        _maybe_ollama(a, job2, cv_text, lang)
    except Exception as e:  # pragma: no cover - defensive
        log.info("Ollama step failed: %s", e)
    out = dict(f)
    out.update({"feature_version": FEATURE_VERSION, "predicted_score": float(score),
                "model_version": version, "recommendation_rule": pred["rule"]})
    return a, out
