"""Feature extraction for the local ranker. Imported by BOTH training/train.py and the app engine (no copies, so
training and serving can never drift apart).

Features describe the fit between a job and a CV: semantic similarity (multilingual embeddings, CV chunks of 2-3 lines
vs job-description chunks), required / nice-to-have skill coverage (lexical with aliases + cross-lingual semantic),
dated and *relevant* years vs required years, education level vs requirement, required languages and their stated
level, red flags / mistakes from the rule checker (counts and severities), CV length and structure, the job's
weights and heuristic sub-scores derived from all of that.

Never features: protected attributes (age, gender, marital status, religion, ethnicity, nationality, photo,
disability), personal identifiers (name, location) and the detected CV language or its script ratio - language is a
proxy for ethnicity/nationality and is the axis the fairness report checks. `check_feature_names()` enforces this at
import time.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from ...constants import DEFAULT_WEIGHTS, SCORE_KEYS
from .checker import run_checks, summarize_report
from .dates import fold, prepare_lines
from .lexicon import (EDU_RANK, UNKNOWN_LEVEL_CREDIT, canonical_language, contains_term, degree_level,
                      languages_in, mentions_skill, proficiency_credit, skill_variants)
from .types import ISSUE_CODES, CheckerReport

FEATURE_VERSION = 2   # bump whenever a feature's meaning changes (stored snapshots of another version are recomputed)

# ------------------------------------------------------------------------------------------------ names
_CODE_FEATURES = [f"n_{code}" for code in ISSUE_CODES]
_SECTION_KEYS = ("experience", "education", "skills", "languages", "projects", "summary", "certifications",
                 "contact")

FEATURE_NAMES: list[str] = [
    # job context (requirements and the job's own weights; never anything about the person)
    "job_required_years", "job_edu_req_rank", "job_n_req_skills", "job_n_nice_skills", "job_n_lang_req",
    "w_skills", "w_experience", "w_education", "w_languages", "w_cv_quality",
    # semantic similarity CV <-> job description
    "sim_cv_jd_max", "sim_cv_jd_mean", "sim_cv_jd_top3", "sim_doc", "sim_title_max", "sim_title_roles_wavg",
    "sim_edu_job",
    # required skills
    "req_lex_evidence_ratio", "req_lex_listed_ratio", "req_lex_other_ratio", "req_sem_evidence_mean",
    "req_sem_items_mean", "req_sem_evidence_hi_ratio", "req_sem_items_hi_ratio", "req_credit_est",
    "req_matched_count", "req_missing_count", "req_matched_ratio",
    # nice-to-have skills
    "nice_lex_any_ratio", "nice_sem_max_mean", "nice_credit_est", "nice_matched_ratio",
    # experience
    "years_computed", "years_claimed", "has_claim", "claim_excess", "years_relevant_est", "years_relevant_soft",
    "years_ratio", "years_relevant_ratio", "years_minus_required", "n_work_ranges", "n_education_ranges",
    # education
    "edu_cv_rank", "edu_rank_anywhere", "edu_gap", "edu_meets",
    # languages (required languages listed in the CV and their stated level)
    "lang_listed_ratio", "lang_credit_est",
    # rule checker: counts per issue code
    *_CODE_FEATURES,
    # rule checker: aggregates and severities
    "n_findings", "n_red_flags", "n_mistakes", "max_severity", "max_red_flag_severity", "severity_sum",
    "red_flag_severity_sum", "n_rf_low", "n_rf_medium", "n_rf_high", "n_mis_low", "n_mis_medium", "n_mis_high",
    "penalty_est", "has_email", "has_phone", "n_emails", "n_phones",
    # CV length and structure
    "word_count", "word_count_log", "word_bucket", "n_content_lines", "n_bullets", "bullets_per_role",
    *[f"section_{k}" for k in _SECTION_KEYS], "n_sections", "structure_points_est", "mistake_deduction_est",
    # heuristic sub-scores (also shown as the analysis sub-scores) and their weighted combination
    "sub_skills", "sub_experience", "sub_education", "sub_languages", "sub_cv_quality", "base_est",
    "base_minus_penalty",
]

# Guard: substrings / whole name tokens that must never appear in a feature name.
FORBIDDEN_SUBSTRINGS: tuple[str, ...] = (
    "gender", "marital", "married", "religio", "ethnic", "nationalit", "citizen", "photo", "picture", "disab",
    "birth", "pregnan", "script", "cv_language", "cv_lang", "detected", "latin", "arabic", "kurdish", "sorani",
    "english", "tribe", "surname", "address",
)
FORBIDDEN_TOKENS: frozenset[str] = frozenset({
    "age", "sex", "dob", "race", "ckb", "ar", "en", "religion", "name", "city", "location", "veteran",
})


def check_feature_names(names) -> None:
    """Raise ValueError when a name refers to a protected attribute, a personal identifier or the CV language."""
    bad = []
    for n in names:
        low = str(n).lower()
        if any(s in low for s in FORBIDDEN_SUBSTRINGS) or set(low.split("_")) & FORBIDDEN_TOKENS:
            bad.append(n)
    if bad:
        raise ValueError(f"forbidden feature names (protected attribute / CV language): {bad}")


check_feature_names(FEATURE_NAMES)
assert len(FEATURE_NAMES) == len(set(FEATURE_NAMES)), "duplicate feature names"

# ------------------------------------------------------------------------------------------------ constants
EDU_GAP_SCORE = {0: 100.0, -1: 60.0, -2: 30.0}
STRUCTURE_POINTS = {"contact": 15, "summary": 10, "experience": 20, "bullets": 5, "education": 15, "skills": 15,
                    "languages": 10, "extras": 10}
MISTAKE_DEDUCTIONS = {"spelling": 4.0, "grammar": 5.0, "formatting": 6.0, "email_invalid": 8.0,
                      "phone_invalid": 8.0, "missing_contact": 10.0}
PENALTY_POINTS = {"red_flag": {"low": 3.0, "medium": 6.0, "high": 10.0},
                  "mistake": {"low": 1.0, "medium": 2.0, "high": 4.0}}
PENALTY_CAP = 25.0
SEV_RANK = {"low": 1, "medium": 2, "high": 3}

# similarity thresholds (cosine, paraphrase-multilingual-MiniLM-L12-v2)
SKILL_EVIDENCE_SIM = 0.55     # required skill vs an experience/projects chunk -> counts as evidenced
SKILL_ITEM_SIM = 0.72         # required skill vs one item of the skills list -> counts as listed
ROLE_SAME_SIM = 0.62          # work title vs job title -> same kind of role
ROLE_RELATED_SIM = 0.48       # -> related role (half credit)
FIELD_FIT_SIM = 0.45          # field of study vs job title / the job's degree line -> field fits
FIELD_RELATED_SIM = 0.30

MAX_CHUNK_LINES = 3
MAX_CHUNK_WORDS = 50
_ITEM_SPLIT_RE = re.compile(r"[,،;|•·▪●◦\t/]|\s[-–—]\s")
_ITEM_STRIP = " .;:-–—•·*▪●◦‏‎()[]"
_WS_RE = re.compile(r"\s+")
# "Title – Employer, City" / "Employer | Title" / "Title @ Employer"
_TITLE_SPLIT_RE = re.compile(r"\s+[–—-]\s+|\s+\|\s+|\s+@\s+")
_PART_STRIP = " .;:-–—•·*▪●◦°٠‏‎()[]«»\"'"
# education: split a degree line into parts, drop institutions / dates, strip degree words -> field of study
_EDU_SPLIT_RE = re.compile(r"\s+[–—-]\s+|\s+\|\s+|[,،;()]")
_INSTITUTION_RE = re.compile(
    r"(?i)univers|college|institut|school|academy|polytechnic|جامعة|كلية|معهد|أكاديمية|مدرسة|ثانوية|زانکۆ|زانكۆ"
    r"|زانكو|کۆلێژ|كۆلێژ|پەیمانگا|ئامادەیی|قوتابخانە")
_DEGREE_WORDS_RE = re.compile(
    r"(?i)\b(?:bachelor(?:'s|s)?|master(?:'s|s)?|doctor(?:ate)?|ph\.?\s?d\.?|b\.?\s?sc\.?|m\.?\s?sc\.?|b\.?\s?a\.?"
    r"|m\.?\s?a\.?|b\.?\s?eng\.?|m\.?\s?eng\.?|mba|diploma|degree|high\s+school|associate|of|in|a|an|the"
    r"|or\s+(?:a\s+)?related\s+field|or\s+equivalent|related\s+field)\b"
    r"|شهادة|بكالوريوس|بكالوريوس|ماجستير|دكتوراه|دبلوم|(?<!\S)في(?!\S)|أو\s+تخصص\s+ذي\s+صلة|أو\s+ما\s+يعادلها"
    r"|بڕوانامەی|بڕوانامە|بەکالۆریۆس|بەكالۆریۆس|ماستەر|دکتۆرا|دبلۆم|(?<!\S)لە(?!\S)|یان\s+بوارێکی\s+پەیوەندیدار")
_JD_DEGREE_RE = re.compile(r"(?i)\b(?:degree|bachelor|master|diploma|ph\.?d)|بكالوريوس|شهادة|ماجستير|دبلوم"
                           r"|بڕوانامە|بەکالۆریۆس|ماستەر|دبلۆم")
_DIGITS_RE = re.compile(r"[0-9٠-٩۰-۹]+(?:\s*[/.\-–—]\s*[0-9٠-٩۰-۹]+)*")


def _title_parts(hint: str) -> list[str]:
    """Up to 3 parts of a role's title hint (title / employer / city); long sentences only as a last resort."""
    parts = [p.strip(_PART_STRIP)[:100] for p in _TITLE_SPLIT_RE.split(hint or "")]
    parts = [p for p in parts if p and any(ch.isalpha() for ch in p)]
    short = [p for p in parts if len(p.split()) <= 10]
    return (short or parts)[:3]


def _field_of_study(text: str) -> str:
    t = _DEGREE_WORDS_RE.sub(" ", text or "")
    return _WS_RE.sub(" ", t).strip(_PART_STRIP)


# ------------------------------------------------------------------------------------------------ text units
@dataclass
class CVUnits:
    chunks: list[tuple[str, str]] = field(default_factory=list)     # (section, text)
    items: list[str] = field(default_factory=list)                  # skills-list items
    roles: list[tuple[list[str], int, int]] = field(default_factory=list)  # (title parts, start idx, end idx excl.)
    evidence_f: str = ""                                            # folded experience + projects text
    skills_f: str = ""                                              # folded skills section text
    other_f: str = ""                                               # folded rest (summary, certificates, header)
    education_f: str = ""
    all_f: str = ""
    language_lines_f: list[str] = field(default_factory=list)
    n_content_lines: int = 0
    n_bullets: int = 0
    edu_fields: list[str] = field(default_factory=list)            # fields of study from education lines


@dataclass
class JobUnits:
    title: str = ""
    chunks: list[str] = field(default_factory=list)
    req: list[str] = field(default_factory=list)
    nice: list[str] = field(default_factory=list)
    langs: list[str] = field(default_factory=list)       # as written in the job
    edu_req: str = "any"
    required_years: float = 0.0
    weights: dict = field(default_factory=dict)          # normalised to sum 1
    edu_fields: list[str] = field(default_factory=list)  # field of study named in the description's degree line


def _month_idx(d: date) -> int:
    return d.year * 12 + d.month - 1


def _content_of(ln) -> str:
    if ln.heading and ln.inline:
        i = ln.text.find(":")
        return ln.text[i + 1:].strip() if i >= 0 else ""
    return ln.text


def cv_units(cv_text: str, report: CheckerReport, today: date) -> CVUnits:
    lines = prepare_lines(cv_text or "")
    u = CVUnits()
    has_headings = any(ln.heading for ln in lines)
    first_nonblank = next((ln.idx for ln in lines if not ln.blank), -1)
    cur: list[str] = []
    cur_sec = None
    cur_words = 0
    ev, sk, oth, edu, allt = [], [], [], [], []

    def flush():
        nonlocal cur, cur_words
        if cur:
            u.chunks.append((cur_sec or "other", "\n".join(cur)))
        cur, cur_words = [], 0

    for ln in lines:
        if ln.blank:
            flush()
            continue
        if ln.protected or ln.section in ("personal", "references"):
            continue
        if ln.heading and not ln.inline:
            flush()
            continue
        text = _content_of(ln).strip(" -*•·▪●◦–")
        if not text:
            continue
        sec = ln.section
        if ln.contact:
            continue
        if sec == "header":
            # the first line is the person's name; short header lines are name / title / location lines
            if ln.idx == first_nonblank or (has_headings and ln.words <= 6):
                continue
        u.n_content_lines += 1
        if sec == "experience" and ln.bullet:
            u.n_bullets += 1
        f = fold(text)
        allt.append(f)
        if sec in ("experience", "projects"):
            ev.append(f)
        elif sec == "skills":
            sk.append(f)
            left, sep, right = text.partition(":")
            body = right if sep and len(left.split()) <= 4 and right.strip() else text
            for part in _ITEM_SPLIT_RE.split(body):
                p = part.strip(_ITEM_STRIP)
                if 2 <= len(p) <= 50 and len(p.split()) <= 6 and any(ch.isalpha() for ch in p):
                    u.items.append(p)
        elif sec == "languages":
            u.language_lines_f.append(f)
        else:
            oth.append(f)
        if sec == "education":
            edu.append(f)
            for part in _EDU_SPLIT_RE.split(text):
                part = _DIGITS_RE.sub(" ", part).strip(_PART_STRIP)
                if len(u.edu_fields) < 6 and any(ch.isalpha() for ch in part) and not _INSTITUTION_RE.search(part):
                    fld = _field_of_study(part)
                    if sum(ch.isalpha() for ch in fld) >= 3 and fld not in u.edu_fields:
                        u.edu_fields.append(fld[:80])
        if sec != cur_sec or len(cur) >= MAX_CHUNK_LINES or cur_words + ln.words > MAX_CHUNK_WORDS:
            flush()
            cur_sec = sec
        cur.append(text)
        cur_words += ln.words
    flush()
    u.evidence_f = "\n".join(ev)
    u.skills_f = "\n".join(sk)
    u.other_f = "\n".join(oth)
    u.education_f = "\n".join(edu)
    u.all_f = "\n".join(allt)
    t_idx = _month_idx(today)
    for r in report.work_ranges:
        s = _month_idx(r.start)
        e = (t_idx + 1) if r.end is None else _month_idx(r.end) + 1
        if e <= s:
            continue
        # title hint = nearby title / employer lines joined with " – " (order varies by layout): keep every part
        u.roles.append((_title_parts(r.title_hint or "") or ["-"], s, e))
    # inline languages lines ("Languages: English, Arabic") are headings of the languages section
    for ln in lines:
        if ln.heading == "languages" and ln.inline and not ln.protected:
            u.language_lines_f.append(fold(_content_of(ln)))
    return u


def _norm_weights(weights: dict | None) -> dict:
    w = dict(DEFAULT_WEIGHTS)
    for k, v in (weights or {}).items():
        if k in w:
            try:
                w[k] = max(0.0, float(v))
            except (TypeError, ValueError):
                pass
    tot = sum(w[k] for k in SCORE_KEYS) or 1.0
    return {k: w[k] / tot for k in SCORE_KEYS}


def job_units(job: dict) -> JobUnits:
    job = job or {}
    title = str(job.get("title") or "").strip()
    desc = str(job.get("description") or "")
    chunks: list[str] = []
    cur: list[str] = []
    edu_fields: list[str] = []
    for raw in desc.splitlines():
        t = raw.strip(" -*•·▪●◦–\t")
        if t and len(edu_fields) < 2 and _JD_DEGREE_RE.search(t):
            fld = _field_of_study(t.partition(":")[2] if ":" in t[:20] else t)
            if sum(ch.isalpha() for ch in fld) >= 3:
                edu_fields.append(fld[:120])
        if not t:
            if cur:
                chunks.append("\n".join(cur))
                cur = []
            continue
        cur.append(t)
        if len(cur) >= MAX_CHUNK_LINES:
            chunks.append("\n".join(cur))
            cur = []
    if cur:
        chunks.append("\n".join(cur))
    if not chunks:
        chunks = [title or "-"]
    req = [str(s).strip() for s in (job.get("required_skills") or []) if str(s or "").strip()]
    nice = [str(s).strip() for s in (job.get("nice_skills") or []) if str(s or "").strip()]
    langs = [str(s).strip() for s in (job.get("languages_req") or []) if str(s or "").strip()]
    edu_req = str(job.get("education_req") or "any")
    if edu_req not in EDU_RANK:
        edu_req = "any"
    try:
        years = max(0.0, float(job.get("required_years") or 0))
    except (TypeError, ValueError):
        years = 0.0
    return JobUnits(title or "-", chunks, req, nice, langs, edu_req, years, _norm_weights(job.get("weights")),
                    edu_fields)


def collect_texts(job: dict, cv_text: str, report: CheckerReport, today: date) -> list[str]:
    """Every text compute() will embed for this pair (train.py batch-encodes them up front)."""
    u = cv_units(cv_text, report, today)
    j = job_units(job)
    return _texts(u, j)[0]


def _texts(u: CVUnits, j: JobUnits) -> tuple[list[str], dict[str, slice]]:
    parts = [("chunks", [t for _, t in u.chunks]), ("items", u.items), ("roles", [p for r in u.roles for p in r[0]]),
             ("title", [j.title]), ("jd", j.chunks), ("req", j.req), ("nice", j.nice), ("edu", u.edu_fields),
             ("jd_edu", j.edu_fields)]
    texts: list[str] = []
    sl: dict[str, slice] = {}
    for name, lst in parts:
        sl[name] = slice(len(texts), len(texts) + len(lst))
        texts.extend(lst)
    return texts, sl


# ------------------------------------------------------------------------------------------------ helpers
def _max_or0(a: np.ndarray, axis=None):
    if a.size == 0:
        return 0.0 if axis is None else np.zeros(a.shape[1 - axis] if a.ndim == 2 else 0, dtype=np.float32)
    return a.max(axis=axis)


def _union_years(roles: list[tuple[list[str], int, int]], rel: list[float]) -> float:
    """Sum over months of the best relevance of any role active that month (overlaps counted once)."""
    best: dict[int, float] = {}
    for (_, s, e), w in zip(roles, rel):
        for m in range(s, min(e, s + 12 * 60)):
            if w > best.get(m, -1.0):
                best[m] = w
    return sum(best.values()) / 12.0


def _role_relevance(sim: float) -> float:
    if sim >= ROLE_SAME_SIM:
        return 1.0
    if sim >= ROLE_RELATED_SIM:
        return 0.5
    return 0.0


def _soft(sim: float, lo: float = 0.3, hi: float = 0.7) -> float:
    return float(min(1.0, max(0.0, (sim - lo) / (hi - lo))))


@dataclass
class FeatureResult:
    features: dict[str, float]
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    nice_matched: list[str] = field(default_factory=list)
    edu_level: str = ""
    langs_listed: dict[str, float] = field(default_factory=dict)   # required language (as written) -> credit
    langs_missing: list[str] = field(default_factory=list)
    report: CheckerReport | None = None
    listed_only: list[str] = field(default_factory=list)   # required skills found, but not in experience/projects
    nice_missing: list[str] = field(default_factory=list)


def compute(job: dict, cv_text: str, report: CheckerReport | None = None, embedder=None,
            today: date | None = None, visual_order: bool = False) -> FeatureResult:
    """Features + details used by the engine (matched/missing skills, detected degree, listed languages)."""
    today = today or date.today()
    if report is None:
        report = run_checks(cv_text or "", job, today, visual_order=visual_order)
    if embedder is None:
        from .embeddings import get_embedder
        embedder = get_embedder()
    u = cv_units(cv_text, report, today)
    j = job_units(job)
    texts, sl = _texts(u, j)
    E = embedder.encode(texts) if texts else np.zeros((0, 384), dtype=np.float32)
    E = np.asarray(E, dtype=np.float32)
    Ec, Ei, Er = E[sl["chunks"]], E[sl["items"]], E[sl["roles"]]
    et, Ej, Ereq, Enice = E[sl["title"]][0], E[sl["jd"]], E[sl["req"]], E[sl["nice"]]
    f: dict[str, float] = {}

    # ---- job context
    f["job_required_years"] = j.required_years
    f["job_edu_req_rank"] = float(EDU_RANK[j.edu_req])
    f["job_n_req_skills"] = float(len(j.req))
    f["job_n_nice_skills"] = float(len(j.nice))
    f["job_n_lang_req"] = float(len(j.langs))
    for k in SCORE_KEYS:
        f[f"w_{k}"] = j.weights[k]

    # ---- semantic similarity
    secs = [s for s, _ in u.chunks]
    if len(Ec):
        S = Ec @ Ej.T
        best_per_chunk = S.max(axis=1)
        f["sim_cv_jd_max"] = float(S.max())
        f["sim_cv_jd_mean"] = float(S.max(axis=0).mean())
        f["sim_cv_jd_top3"] = float(np.sort(best_per_chunk)[-3:].mean())
        dc, dj = Ec.mean(axis=0), Ej.mean(axis=0)
        f["sim_doc"] = float(dc @ dj / ((np.linalg.norm(dc) * np.linalg.norm(dj)) or 1.0))
        t_chunks = Ec @ et
    else:
        f["sim_cv_jd_max"] = f["sim_cv_jd_mean"] = f["sim_cv_jd_top3"] = f["sim_doc"] = 0.0
        t_chunks = np.zeros(0, dtype=np.float32)
    t_parts = Er @ et if len(Er) else np.zeros(0, dtype=np.float32)
    t_roles = np.zeros(len(u.roles), dtype=np.float32)
    k = 0
    for i, (parts, _, _) in enumerate(u.roles):
        t_roles[i] = float(t_parts[k:k + len(parts)].max())
        k += len(parts)
    f["sim_title_max"] = float(max(_max_or0(t_chunks), _max_or0(t_roles)))
    months = np.array([max(1, e - s) for _, s, e in u.roles], dtype=np.float32)
    f["sim_title_roles_wavg"] = float((t_roles * months).sum() / months.sum()) if len(t_roles) else 0.0
    edu_idx = [i for i, s in enumerate(secs) if s == "education"]
    sim_edu = float(_max_or0(t_chunks[edu_idx])) if edu_idx else 0.0
    Eedu, Ejedu = E[sl["edu"]], E[sl["jd_edu"]]
    if len(Eedu):       # field of study vs the job title and the field named in the job's degree line
        anchors = np.vstack([et[None, :], Ejedu]) if len(Ejedu) else et[None, :]
        sim_edu = max(sim_edu, float((Eedu @ anchors.T).max()))
    f["sim_edu_job"] = sim_edu

    # ---- skills
    ev_idx = [i for i, s in enumerate(secs) if s in ("experience", "projects")]
    Eev = Ec[ev_idx] if ev_idx else np.zeros((0, E.shape[1] if E.ndim == 2 else 384), dtype=np.float32)

    def skill_block(skills: list[str], Es: np.ndarray):
        out = []
        sim_ev = (Es @ Eev.T).max(axis=1) if len(Es) and len(Eev) else np.zeros(len(skills), dtype=np.float32)
        sim_it = (Es @ Ei.T).max(axis=1) if len(Es) and len(Ei) else np.zeros(len(skills), dtype=np.float32)
        for i, s in enumerate(skills):
            var = skill_variants(s)
            lex_ev = mentions_skill(u.evidence_f, var)
            lex_sk = (not lex_ev) and mentions_skill(u.skills_f, var)
            lex_other = (not lex_ev and not lex_sk) and mentions_skill(u.other_f, var)
            sem_ev, sem_it = float(sim_ev[i]), float(sim_it[i])
            if lex_ev:
                credit = 1.0
            elif lex_sk:
                credit = 0.5
            elif sem_ev >= SKILL_EVIDENCE_SIM:
                credit = 1.0
            elif sem_it >= SKILL_ITEM_SIM:
                credit = 0.5
            else:
                credit = 0.0
            out.append({"skill": s, "lex_ev": lex_ev, "lex_sk": lex_sk, "lex_other": lex_other,
                        "sem_ev": sem_ev, "sem_it": sem_it, "credit": credit})
        return out

    req = skill_block(j.req, Ereq)
    nice = skill_block(j.nice, Enice)
    nr = len(req) or 1
    f["req_lex_evidence_ratio"] = sum(r["lex_ev"] for r in req) / nr if req else 1.0
    f["req_lex_listed_ratio"] = sum(r["lex_sk"] for r in req) / nr if req else 0.0
    f["req_lex_other_ratio"] = sum(r["lex_other"] for r in req) / nr if req else 0.0
    f["req_sem_evidence_mean"] = sum(r["sem_ev"] for r in req) / nr if req else 1.0
    f["req_sem_items_mean"] = sum(r["sem_it"] for r in req) / nr if req else 1.0
    f["req_sem_evidence_hi_ratio"] = sum(r["sem_ev"] >= SKILL_EVIDENCE_SIM for r in req) / nr if req else 1.0
    f["req_sem_items_hi_ratio"] = sum(r["sem_it"] >= SKILL_ITEM_SIM for r in req) / nr if req else 1.0
    req_credit = sum(r["credit"] for r in req) / nr if req else 1.0
    f["req_credit_est"] = req_credit
    matched = [r["skill"] for r in req if r["credit"] > 0 or r["lex_other"]]
    missing = [r["skill"] for r in req if not (r["credit"] > 0 or r["lex_other"])]
    f["req_matched_count"] = float(len(matched))
    f["req_missing_count"] = float(len(missing))
    f["req_matched_ratio"] = len(matched) / nr if req else 1.0
    nn = len(nice) or 1
    f["nice_lex_any_ratio"] = sum(r["lex_ev"] or r["lex_sk"] or r["lex_other"] for r in nice) / nn if nice else 0.0
    f["nice_sem_max_mean"] = sum(max(r["sem_ev"], r["sem_it"]) for r in nice) / nn if nice else 0.0
    nice_credit = sum(r["credit"] for r in nice) / nn if nice else 0.0
    f["nice_credit_est"] = nice_credit
    nice_matched = [r["skill"] for r in nice if r["credit"] > 0 or r["lex_other"]]
    f["nice_matched_ratio"] = len(nice_matched) / nn if nice else 0.0

    # ---- experience
    s = summarize_report(report)
    yc = float(report.computed_years or 0.0)
    f["years_computed"] = yc
    f["years_claimed"] = float(s["claimed_years"])
    f["has_claim"] = float(s["has_claim"])
    f["claim_excess"] = float(s["claim_excess"])
    rel = [_role_relevance(float(x)) for x in t_roles]
    soft = [_soft(float(x)) for x in t_roles]
    y_rel = _union_years(u.roles, rel) if u.roles else 0.0
    f["years_relevant_est"] = y_rel
    f["years_relevant_soft"] = _union_years(u.roles, soft) if u.roles else 0.0
    ry = j.required_years
    f["years_ratio"] = min(1.0, yc / ry) if ry > 0 else 1.0
    f["years_relevant_ratio"] = min(1.0, y_rel / ry) if ry > 0 else 1.0
    f["years_minus_required"] = yc - ry
    f["n_work_ranges"] = float(len(report.work_ranges))
    f["n_education_ranges"] = float(len(report.education_ranges))

    # ---- education
    edu_level = degree_level(u.education_f) if u.education_f else ""
    any_level = degree_level(u.all_f)
    cv_rank = EDU_RANK.get(edu_level, 0) if edu_level else 0
    req_rank = EDU_RANK[j.edu_req]
    f["edu_cv_rank"] = float(cv_rank)
    f["edu_rank_anywhere"] = float(EDU_RANK.get(any_level, 0) if any_level else 0)
    f["edu_gap"] = float(cv_rank - req_rank) if req_rank else 0.0
    f["edu_meets"] = 1.0 if (req_rank == 0 or (cv_rank and cv_rank >= req_rank)) else 0.0

    # ---- languages
    listed: dict[str, float] = {}
    for line_f in u.language_lines_f:
        for part in re.split(r"[,،;|•·▪●]", line_f):
            names = languages_in(part)
            if not names:
                continue
            credit = proficiency_credit(part)
            for nm in names:
                c = UNKNOWN_LEVEL_CREDIT if credit is None else credit
                listed[nm] = max(listed.get(nm, 0.0), c)
    lang_credits = []
    langs_listed: dict[str, float] = {}
    langs_missing: list[str] = []
    for name in j.langs:
        key = canonical_language(name)
        c = listed.get(key)
        if c is None:
            # unknown language name: plain mention in the languages lines
            c = UNKNOWN_LEVEL_CREDIT if any(contains_term(lf, fold(name)) for lf in u.language_lines_f) else 0.0
        lang_credits.append(c)
        if c > 0:
            langs_listed[name] = c
        else:
            langs_missing.append(name)
    nl = len(lang_credits) or 1
    f["lang_listed_ratio"] = sum(c > 0 for c in lang_credits) / nl if lang_credits else 1.0
    lang_credit = sum(lang_credits) / nl if lang_credits else 1.0
    f["lang_credit_est"] = lang_credit

    # ---- rule checker
    for code in ISSUE_CODES:
        f[f"n_{code}"] = float(s[f"n_{code}"])
    for k in ("n_findings", "n_red_flags", "n_mistakes", "max_severity", "max_red_flag_severity", "severity_sum",
              "red_flag_severity_sum", "has_email", "has_phone", "n_emails", "n_phones"):
        f[k] = float(s[k])
    sev_counts = {(k, v): 0 for k in ("red_flag", "mistake") for v in ("low", "medium", "high")}
    penalty = 0.0
    for fi in report.findings:
        key = (fi.kind, fi.severity if fi.severity in SEV_RANK else "low")
        sev_counts[key] += 1
        penalty += PENALTY_POINTS[key[0]][key[1]]
    for sev in ("low", "medium", "high"):
        f[f"n_rf_{sev}"] = float(sev_counts[("red_flag", sev)])
        f[f"n_mis_{sev}"] = float(sev_counts[("mistake", sev)])
    penalty = min(PENALTY_CAP, penalty)
    f["penalty_est"] = penalty

    # ---- length and structure
    wc = int(report.word_count or 0)
    f["word_count"] = float(wc)
    f["word_count_log"] = math.log1p(wc)
    f["word_bucket"] = float(0 if wc < 150 else 1 if wc < 300 else 2 if wc < 600 else 3 if wc < 1000 else 4)
    f["n_content_lines"] = float(u.n_content_lines)
    f["n_bullets"] = float(u.n_bullets)
    n_roles = len(report.work_ranges)
    bpr = u.n_bullets / n_roles if n_roles else 0.0
    f["bullets_per_role"] = bpr
    sec = report.sections or {}
    for k in _SECTION_KEYS:
        f[f"section_{k}"] = float(bool(sec.get(k)))
    f["n_sections"] = float(sum(bool(sec.get(k)) for k in _SECTION_KEYS))
    points = (STRUCTURE_POINTS["contact"] * bool(sec.get("contact"))
              + STRUCTURE_POINTS["summary"] * bool(sec.get("summary"))
              + STRUCTURE_POINTS["experience"] * bool(sec.get("experience"))
              + STRUCTURE_POINTS["bullets"] * (n_roles > 0 and bpr >= 2.0)
              + STRUCTURE_POINTS["education"] * bool(sec.get("education"))
              + STRUCTURE_POINTS["skills"] * bool(sec.get("skills"))
              + STRUCTURE_POINTS["languages"] * bool(sec.get("languages"))
              + STRUCTURE_POINTS["extras"] * bool(sec.get("projects") or sec.get("certifications")))
    deduction = sum(MISTAKE_DEDUCTIONS.get(code, 0.0) * s[f"n_{code}"] for code in MISTAKE_DEDUCTIONS)
    f["structure_points_est"] = float(points)
    f["mistake_deduction_est"] = float(deduction)

    # ---- heuristic sub-scores (same shape as the documented label formula)
    if j.req:
        skills = 100.0 * (0.85 * req_credit + 0.15 * nice_credit) if j.nice else 100.0 * req_credit
    else:
        skills = 100.0 * (0.85 + 0.15 * nice_credit) if j.nice else 100.0
    experience = min(100.0, 70.0 + 15.0 * y_rel) if ry <= 0 else 100.0 * min(1.0, y_rel / ry)
    if req_rank == 0:
        education = 100.0
    elif not cv_rank:
        education = 0.0
    else:
        gap = cv_rank - req_rank
        if j.edu_req in ("any", "high_school") or f["sim_edu_job"] >= FIELD_FIT_SIM:
            field_factor = 1.0
        elif f["sim_edu_job"] >= FIELD_RELATED_SIM:
            field_factor = 0.8
        else:
            field_factor = 0.5
        education = (100.0 if gap >= 0 else EDU_GAP_SCORE.get(gap, 10.0)) * field_factor
    languages = 100.0 * lang_credit
    cv_quality = max(0.0, min(100.0, points - deduction))
    subs = {"skills": skills, "experience": experience, "education": education, "languages": languages,
            "cv_quality": cv_quality}
    for k in SCORE_KEYS:
        f[f"sub_{k}"] = float(max(0.0, min(100.0, subs[k])))
    base = sum(f[f"sub_{k}"] * j.weights[k] for k in SCORE_KEYS)
    f["base_est"] = float(base)
    f["base_minus_penalty"] = float(max(0.0, min(100.0, base - penalty)))

    clean = {}
    for n in FEATURE_NAMES:
        v = float(f.get(n, 0.0))
        clean[n] = round(v, 6) if math.isfinite(v) else 0.0
    listed_only = [r["skill"] for r in req if r["credit"] < 1.0 and r["skill"] in matched]
    nice_missing = [r["skill"] for r in nice if r["skill"] not in nice_matched]
    return FeatureResult(clean, matched, missing, nice_matched, edu_level, langs_listed, langs_missing, report,
                         listed_only, nice_missing)


def extract_features(job: dict, cv_text: str, report: CheckerReport | None = None, embedder=None,
                     today: date | None = None, visual_order: bool = False) -> dict[str, float]:
    """{name: float} for every FEATURE_NAMES entry (finite Python floats, JSON-safe)."""
    return compute(job, cv_text, report, embedder, today, visual_order).features


def to_vector(features: dict) -> list[float]:
    """Feature dict -> list in FEATURE_NAMES order (extra keys such as 'feature_version' are ignored)."""
    out = []
    for n in FEATURE_NAMES:
        try:
            v = float(features.get(n, 0.0))
        except (TypeError, ValueError):
            v = 0.0
        out.append(v if math.isfinite(v) else 0.0)
    return out


def is_complete(features: dict | None) -> bool:
    """A stored snapshot is usable for training: right FEATURE_VERSION and every feature present."""
    if not isinstance(features, dict):
        return False
    try:
        if int(features.get("feature_version", -1)) != FEATURE_VERSION:
            return False
    except (TypeError, ValueError):
        return False
    return all(n in features for n in FEATURE_NAMES)
