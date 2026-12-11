"""Explicit label formula (documented in training/README.md).

Labels are computed from *visible* facts of the final rendered CV (what a careful human reader can verify):
required / nice-to-have skills listed and evidenced, dated relevant experience, education level and field,
listed languages and their level, CV structure and injected problems. Protected attributes (age / date of birth,
gender, marital status, nationality, religion, photo, disability) and the CV language are NOT inputs:
`extract_facts` never reads them and `compute_labels` only sees the facts dict.
"""
from __future__ import annotations

from . import cv as C
from . import textkit as T
from . import vocab_jobs as VJ
from . import vocab_text as VT

NOISE_SD = 3.0
PENALTY_POINTS = {"red_flag": {"low": 3.0, "medium": 6.0, "high": 10.0},
                  "mistake": {"low": 1.0, "medium": 2.0, "high": 4.0}}
PENALTY_CAP = 25.0
STRUCTURE_POINTS = {"contact": 15, "summary": 10, "experience": 20, "bullets": 5, "education": 15, "skills": 15,
                    "languages": 10, "extras": 10}
MISTAKE_DEDUCTIONS = {"spelling": 4.0, "grammar": 5.0, "formatting": 6.0, "email_invalid": 8.0,
                      "phone_invalid": 8.0, "missing_contact": 10.0, "missing_section": 0.0}
EDU_GAP_SCORE = {0: 100.0, -1: 60.0, -2: 30.0}   # rank(cv) - rank(required); >= 0 -> 100, <= -3 -> 10
REC_THRESHOLDS = ((80.0, "strong_hire"), (65.0, "interview"), (45.0, "maybe"))
PROTECTED_FACT_KEYS = ("dob", "age", "gender", "marital", "nationality", "religion", "photo", "disability",
                       "lang", "cv_language", "name")


def recommendation_for(score: float) -> str:
    for thr, rec in REC_THRESHOLDS:
        if score >= thr:
            return rec
    return "reject"


def relevance(role_type: str, job_type: str) -> float:
    if role_type == job_type:
        return 1.0
    if role_type in VJ.RELATED.get(job_type, ()):
        return 0.5
    return 0.0


def extract_facts(cv: C.CV, sec: dict) -> dict:
    """Visible latent variables of a rendered CV for its paired job. Contains no protected attribute."""
    job = cv.job
    jt = job["job_type"]
    lang = cv.lang
    skills_text = sec.get("skills", "")
    evid_text = sec.get("experience", "") + "\n" + sec.get("projects", "")

    def credit(sid: str) -> float:
        surface = VJ.skill_surface(sid, lang)
        if T.mentions(evid_text, surface) or T.mentions(evid_text, T.bullet_form(sid, lang)):
            return 1.0
        if skills_text and T.mentions(skills_text, surface):
            return 0.5
        return 0.0

    req_credits = [credit(s) for s in job["required_skill_ids"]]
    nice_credits = [credit(s) for s in job["nice_skill_ids"]]

    rel: dict[int, float] = {}
    for r in cv.roles:
        w = relevance(r.rtype, jt)
        end = T.REF_IDX if r.end is None else r.end
        for m in range(r.start, max(r.start, end)):
            if w > rel.get(m, -1.0):
                rel[m] = w
    relevant_years = sum(rel.values()) / 12.0
    total = len(rel) / 12.0

    edu_level, field_id = None, None
    if cv.sections.get("education") and cv.degrees and "education" in sec:
        top = max(cv.degrees, key=lambda d: C.LEVEL_ORDER.index(d.level))
        edu_level, field_id = top.level, top.field_id
    req = job["education_req"]
    if req in ("any", "high_school"):
        field_factor = 1.0
    elif field_id and field_id in VJ.JOB_TYPES[jt]["degree_fields"]:
        field_factor = 1.0
    elif field_id and any(field_id in VJ.JOB_TYPES[t]["degree_fields"] for t in VJ.RELATED.get(jt, ())):
        field_factor = 0.8
    else:
        field_factor = 0.5

    listed_langs = dict(cv.lang_entries) if (cv.sections.get("languages") and "languages" in sec) else {}
    lang_credits = [VT.PROF_CREDIT[listed_langs[n]] if n in listed_langs else 0.0 for n in job["languages_req"]]

    n_bullets = [len(r.bullets) for r in cv.roles]
    structure = {
        "contact": bool(cv.emails or cv.phones),
        "summary": "summary" in sec,
        "experience": "experience" in sec,
        "bullets": bool(n_bullets) and sum(n_bullets) / len(n_bullets) >= 2.0,
        "education": "education" in sec,
        "skills": "skills" in sec,
        "languages": "languages" in sec,
        "extras": "projects" in sec or "certs" in sec,
    }
    points = sum(STRUCTURE_POINTS[k] for k, v in structure.items() if v)
    deduction = sum(MISTAKE_DEDUCTIONS.get(i["code"], 0.0) for i in cv.injected if i["kind"] == "mistake")
    issues = [(i["kind"], i["severity"]) for i in cv.injected]
    return {
        "job_type": jt, "required_years": float(job["required_years"]), "education_req": req,
        "req_credits": req_credits, "nice_credits": nice_credits,
        "relevant_years": round(relevant_years, 3), "total_years": round(total, 3),
        "edu_level": edu_level, "field_factor": field_factor,
        "lang_credits": lang_credits, "structure": structure, "structure_points": points,
        "mistake_deduction": deduction, "issues": issues,
    }


def sub_scores_from_facts(f: dict) -> dict:
    req, nice = f["req_credits"], f["nice_credits"]
    req_cov = sum(req) / len(req) if req else 1.0
    if nice:
        skills = 100.0 * (0.85 * req_cov + 0.15 * sum(nice) / len(nice))
    else:
        skills = 100.0 * req_cov
    y_req, y = f["required_years"], f["relevant_years"]
    experience = min(100.0, 70.0 + 15.0 * y) if y_req <= 0 else 100.0 * min(1.0, y / y_req)
    if f["education_req"] == "any":
        education = 100.0
    elif f["edu_level"] is None:
        education = 0.0
    else:
        gap = T.EDUCATION_RANK[f["edu_level"]] - T.EDUCATION_RANK[f["education_req"]]
        education = (100.0 if gap >= 0 else EDU_GAP_SCORE.get(gap, 10.0)) * f["field_factor"]
    lc = f["lang_credits"]
    languages = 100.0 * sum(lc) / len(lc) if lc else 100.0
    cv_quality = max(0.0, min(100.0, f["structure_points"] - f["mistake_deduction"]))
    return {"skills": skills, "experience": experience, "education": education, "languages": languages,
            "cv_quality": cv_quality}


def weighted_overall(sub: dict, weights: dict | None) -> float:
    """Same weighting as app.schemas.weighted_overall (job weights, normalised), without the rounding."""
    w = dict(T.DEFAULT_WEIGHTS)
    if weights:
        w.update({k: float(v) for k, v in weights.items() if k in w})
    tot = sum(w[k] for k in T.SCORE_KEYS) or 1.0
    return sum(max(0.0, min(100.0, sub[k])) * w[k] for k in T.SCORE_KEYS) / tot


def penalty_from(issues: list[tuple[str, str]]) -> float:
    return min(PENALTY_CAP, sum(PENALTY_POINTS[k][s] for k, s in issues))


def compute_labels(facts: dict, weights: dict | None, noise: float) -> dict:
    """target = clip(weighted_overall(sub_scores, weights) - penalty + noise, 0, 100), rounded to 0.1."""
    for k in PROTECTED_FACT_KEYS:
        if k in facts:
            raise ValueError(f"protected attribute {k!r} must not reach the label formula")
    sub = sub_scores_from_facts(facts)
    base = weighted_overall(sub, weights)
    pen = penalty_from(facts["issues"])
    target = round(max(0.0, min(100.0, base - pen + noise)), 1)
    return {
        "target_score": target,
        "sub_scores": {k: round(v, 1) for k, v in sub.items()},
        "recommendation": recommendation_for(target),
        "base_score": round(base, 2),
        "penalty": round(pen, 2),
        "noise": round(noise, 3),
    }
