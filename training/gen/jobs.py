"""Synthetic job descriptions (EN / AR / CKB). Rows carry the Job.to_dict() keys plus id, lang, job_type."""
from __future__ import annotations

import random

from . import textkit as T
from . import vocab_jobs as VJ
from . import vocab_text as VT

SENIORITY = {"junior": 0.25, "mid": 0.35, "senior": 0.28, "lead": 0.12}
SENIORITY_LEVEL = {"junior": 0, "mid": 1, "senior": 2, "lead": 3}
REQ_YEARS = {"junior": {0: 0.5, 1: 0.5}, "mid": {2: 0.35, 3: 0.4, 4: 0.25}, "senior": {5: 0.4, 6: 0.3, 7: 0.3},
             "lead": {7: 0.3, 8: 0.4, 10: 0.3}}
WEIGHT_VARIANTS = [
    {"skills": 50, "experience": 20, "education": 10, "languages": 10, "cv_quality": 10},
    {"skills": 30, "experience": 35, "education": 15, "languages": 10, "cv_quality": 10},
    {"skills": 35, "experience": 25, "education": 25, "languages": 5, "cv_quality": 10},
    {"skills": 40, "experience": 30, "education": 10, "languages": 5, "cv_quality": 15},
]
WEIGHTS_LANGUAGE_HEAVY = {"skills": 30, "experience": 20, "education": 15, "languages": 25, "cv_quality": 10}
WEIGHTS_EDU_HEAVY = {"skills": 35, "experience": 20, "education": 25, "languages": 10, "cv_quality": 10}
LANG_SHARES = {"en": 0.45, "ar": 0.30, "ckb": 0.25}
BASE_LANGUAGE = {"en": "English", "ar": "Arabic", "ckb": "Kurdish"}


def _assign_types_and_langs(n_jobs: int, rng: random.Random) -> list[tuple[str, str]]:
    """Balanced job types; languages close to 45/30/25 and, when n_jobs >= 3*types, every type in every language."""
    types = list(VJ.JOB_TYPE_KEYS)
    per_type: dict[str, int] = {t: n_jobs // len(types) for t in types}
    for t in types[: n_jobs % len(types)]:
        per_type[t] += 1
    quota = {l: int(round(n_jobs * s)) for l, s in LANG_SHARES.items()}
    quota["ckb"] = n_jobs - quota["en"] - quota["ar"]
    pairs: list[tuple[str, str]] = []
    # first pass: one job per (type, language) while quotas allow, rotating the language order
    order = ["en", "ar", "ckb"]
    for i, t in enumerate(types):
        rot = order[i % 3:] + order[: i % 3]
        for lang in rot:
            if per_type[t] > 0 and quota[lang] > 0:
                pairs.append((t, lang))
                per_type[t] -= 1
                quota[lang] -= 1
    # second pass: remaining jobs drawn from the remaining language quota
    rest_langs = [l for l in order for _ in range(quota[l])]
    rng.shuffle(rest_langs)
    k = 0
    for t in types:
        for _ in range(per_type[t]):
            pairs.append((t, rest_langs[k]))
            k += 1
    return pairs


def _years_text(lang: str, y: int, field: str) -> str:
    jt = VT.JD_TEXT[lang]
    if y <= 0:
        return jt["years0"]
    if y == 1:
        return jt["years1"].format(field=field)
    if lang == "ar":
        ys = "سنتين" if y == 2 else (f"{y} سنوات" if y <= 10 else f"{y} سنة")
        return jt["years"].format(y=ys, field=field)
    return jt["years"].format(y=y, field=field)


def make_jobs(n_jobs: int, seed: int) -> list[dict]:
    rng = T.sub_rng(seed, "jobs", "plan")
    pairs = _assign_types_and_langs(n_jobs, rng)
    jobs = []
    for k, (jtype, lang) in enumerate(pairs):
        r = T.sub_rng(seed, f"job{k}", "content")
        jobs.append(_make_job(k, jtype, lang, r))
    return jobs


def _make_job(k: int, jtype: str, lang: str, r: random.Random) -> dict:
    spec = VJ.JOB_TYPES[jtype]
    li = VJ.LANGS.index(lang)
    seniority = T.wchoice(r, SENIORITY)
    years = T.wchoice(r, REQ_YEARS[seniority])
    edu_dist = dict(spec["edu"])
    if seniority == "junior":
        # entry-level postings rarely ask for a postgraduate degree
        trimmed = {k2: v for k2, v in edu_dist.items() if k2 not in ("master", "phd")}
        edu_dist = trimmed or edu_dist
    edu_req = T.wchoice(r, edu_dist)
    hard = [s for s in spec["skills"] if s not in VJ.SOFT_SKILLS]
    n_req = r.randint(4, min(7, len(hard) - 2))
    req = r.sample(hard, n_req)
    rest = [s for s in hard if s not in req]
    nice = r.sample(rest, r.randint(2, min(4, len(rest))))
    soft_pool = list(VJ.SOFT_SKILLS)
    if r.random() < 0.35:
        req.append(r.choice(soft_pool))
    if r.random() < 0.30:
        s = r.choice([x for x in soft_pool if x not in req])
        nice.append(s)

    # languages (canonical English names)
    langs_req = [BASE_LANGUAGE[lang]]
    extra_p = {"en": {"Arabic": 0.5, "Kurdish": 0.25}, "ar": {"English": 0.5, "Kurdish": 0.2},
               "ckb": {"English": 0.5, "Arabic": 0.35}}[lang]
    if jtype in ("customer_service", "receptionist"):
        extra_p = {k2: min(0.9, v + 0.25) for k2, v in extra_p.items()}
    for name, p in extra_p.items():
        if r.random() < p:
            langs_req.append(name)
    if jtype == "translator":
        for name in ("English", "Arabic", "Kurdish"):
            if name not in langs_req and len(langs_req) < 3:
                langs_req.append(name)
        if r.random() < 0.2:
            langs_req.append("Turkish")

    # weights
    if jtype == "translator" and r.random() < 0.7:
        weights = dict(WEIGHTS_LANGUAGE_HEAVY)
    elif jtype in ("legal_officer", "pharmacist") and r.random() < 0.4:
        weights = dict(WEIGHTS_EDU_HEAVY)
    elif r.random() < 0.3:
        weights = dict(r.choice(WEIGHT_VARIANTS))
    else:
        weights = dict(T.DEFAULT_WEIGHTS)

    title = spec["titles"][lang][SENIORITY_LEVEL[seniority]]
    dept = spec["dept"][li]
    city = T.wchoice(r, VT.CITIES[:16], VT.CITY_WEIGHTS[:16])[li]
    etype = T.wchoice(r, {"full_time": 0.8, "contract": 0.1, "part_time": 0.05, "temporary": 0.05})
    field = spec["field"][li]
    deg_field = VJ.FIELDS[r.choice(spec["degree_fields"])][li]
    req_s = [VJ.skill_surface(s, lang) for s in req]
    nice_s = [VJ.skill_surface(s, lang) for s in nice]

    jt = VT.JD_TEXT[lang]
    sep = jt["sep"]
    resp_objs = r.sample(spec["objects"], 3)
    if lang == "en":
        resp = [f"{r.choice(VT.JD_VERBS_EN)} {o[0]}" for o in resp_objs]
    else:
        resp = [f"{r.choice(VT.VERBS[lang])} {o[li]}" for o in resp_objs]
    lang_names = sep.join(VT.LANG_NAMES[n][li] for n in langs_req)
    lines = [title, f"{jt['dept']}: {dept} | {jt['loc']}: {city} | {jt['etype']}: {VT.EMPLOYMENT_WORDS[etype][li]}", "",
             jt["about"], r.choice(jt["intro"]).format(title=title, dept=dept, city=city, field=field), "",
             jt["resp"]] + [f"- {x}" for x in resp] + ["", jt["req"],
             f"- {_years_text(lang, years, field)}", f"- {jt['edu'][edu_req].format(f=deg_field)}",
             f"- {jt['skills']}: {sep.join(req_s)}", f"- {jt['nice']}: {sep.join(nice_s)}",
             f"- {jt['langs']}: {lang_names}"]
    return {
        "id": f"job_{k + 1:03d}",
        "lang": lang,
        "job_type": jtype,
        "seniority": seniority,
        "title": title,
        "department": dept,
        "location": city,
        "employment_type": etype,
        "required_years": float(years),
        "required_skills": req_s,
        "nice_skills": nice_s,
        "education_req": edu_req,
        "languages_req": langs_req,
        "description": "\n".join(lines),
        "weights": weights,
        "required_skill_ids": req,
        "nice_skill_ids": nice,
    }
