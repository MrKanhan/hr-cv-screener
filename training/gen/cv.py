"""Synthetic CV planning (latent profile -> structured CV) and rendering (structured CV -> OCR-like plain text).

RNG streams per CV (see textkit.sub_rng):
  "content"  every label-relevant decision (skills, dates, degrees, languages, sections, injections, bullet text)
  "identity" name, gender, contact details, native language of English CVs, protected attributes
  "style"    layout / formatting choices that never change a label
  "noise"    the Gaussian label noise
Content decisions never branch on identity values, so protected attributes cannot influence the labels.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from . import names as N
from . import textkit as T
from . import vocab_jobs as VJ
from . import vocab_text as VT

TIERS = ("excellent", "good", "average", "weak", "unrelated")
# Latent targets per quality tier. req_cov/nice: share of the job's required / nice-to-have skills listed (and
# evidenced); yrs: relevant years as a multiple of the required years; yrs0: absolute years when the job requires 0;
# edu: shift of the education level relative to the requirement; field: P(degree field matches the job type);
# lang: credit distribution for each required language beyond the first; summary/extras: P(section present).
TIER_PARAMS = {
    "excellent": dict(req_cov=(0.7, 1.0), nice=(0.3, 1.0), yrs=(0.9, 1.6), yrs0=(0.6, 3.0),
                      edu={0: 0.6, 1: 0.3, -1: 0.1}, field=0.95, lang={1.0: 0.75, 0.8: 0.2, 0.6: 0.05},
                      summary=0.97, extras=0.9, bullets=(3, 4), soft=(2, 3), other=(1, 3), offtype=0.10),
    "good": dict(req_cov=(0.55, 0.8), nice=(0.2, 0.6), yrs=(0.6, 1.05), yrs0=(0.2, 1.5),
                 edu={0: 0.55, -1: 0.35, 1: 0.1}, field=0.8, lang={1.0: 0.4, 0.8: 0.3, 0.6: 0.2, 0.3: 0.1},
                 summary=0.9, extras=0.6, bullets=(2, 4), soft=(1, 3), other=(1, 3), offtype=0.2),
    "average": dict(req_cov=(0.3, 0.6), nice=(0.0, 0.4), yrs=(0.35, 0.8), yrs0=(0.1, 1.2),
                    edu={0: 0.45, -1: 0.45, -2: 0.1}, field=0.7,
                    lang={1.0: 0.25, 0.8: 0.25, 0.6: 0.25, 0.3: 0.15, 0.0: 0.1}, summary=0.75, extras=0.35,
                    bullets=(2, 3), soft=(1, 2), other=(1, 3), offtype=0.25),
    "weak": dict(req_cov=(0.0, 0.35), nice=(0.0, 0.2), yrs=(0.05, 0.45), yrs0=(0.1, 0.8),
                 edu={-1: 0.45, -2: 0.35, 0: 0.2}, field=0.55,
                 lang={1.0: 0.2, 0.8: 0.2, 0.6: 0.2, 0.3: 0.2, 0.0: 0.2}, summary=0.5, extras=0.15,
                 bullets=(1, 3), soft=(1, 2), other=(1, 2), offtype=0.3),
}
# an "unrelated" CV is a reasonable CV of another job type (its own domain profile looks like "good"; it was not
# written for this posting, so its language profile is drawn like an "average" one)
TIER_PARAMS["unrelated"] = dict(TIER_PARAMS["good"], offtype=0.15, lang=TIER_PARAMS["average"]["lang"])

DEGREE_YEARS = {"diploma": 2, "bachelor": 4, "master": 2, "phd": 4}
TECH_FIELDS = {"cs", "se", "it", "civil", "architecture", "math", "physics", "biology", "nursing", "pharmacy",
               "statistics", "computer_eng", "comm_eng", "electrical_eng", "mechanical", "automotive",
               "electrical_tech"}
LEVEL_ORDER = ("high_school", "diploma", "bachelor", "master", "phd")


@dataclass
class Role:
    rtype: str
    level: int
    title: str
    company: str
    city: str
    start: int
    end: int | None
    bullets: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)   # skill ids mentioned in the bullets
    fmt: str | None = None                            # date-format override (formatting injection)


@dataclass
class Degree:
    level: str
    field_id: str | None
    name: str
    inst: str
    start: int | None      # year (None = only a graduation year is shown)
    end: int


@dataclass
class CV:
    idx: int
    lang: str
    quality: str
    own_type: str
    job: dict
    cross: bool
    style: dict
    roles: list[Role] = field(default_factory=list)
    degrees: list[Degree] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)
    lang_entries: list[tuple[str, str]] = field(default_factory=list)   # (canonical language, proficiency key)
    summary: list[str] = field(default_factory=list)
    claim: dict | None = None
    projects: list[str] = field(default_factory=list)
    proj_skills: list[str] = field(default_factory=list)
    certs: list[str] = field(default_factory=list)
    sections: dict = field(default_factory=dict)
    person: dict = field(default_factory=dict)
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    address: str = ""
    protected: dict = field(default_factory=dict)
    alt_contact: dict | None = None      # {"value": str, "kind": "email"|"phone", "pos": "header"|"footer"}
    injected: list[dict] = field(default_factory=list)
    protected_strings: list[str] = field(default_factory=list)   # injected sentences (never mutated again)
    meta: dict = field(default_factory=dict)


# --------------------------------------------------------------------------------------------- style
def plan_style(lang: str, rs: random.Random) -> dict:
    fmt = T.wchoice(rs, T.DATE_FORMATS[lang])
    digits = T.wchoice(rs, T.DIGIT_STYLES[lang])
    heads = {k: rs.choice(v) for k, v in VT.HEADINGS[lang].items()}
    deco = rs.choice(["plain", "plain", "colon", "dashes"] + (["upper", "upper"] if lang == "en" else []))
    order = rs.choice([
        ["summary", "experience", "education", "skills", "languages", "projects", "certs"],
        ["summary", "skills", "experience", "education", "projects", "certs", "languages"],
        ["summary", "education", "experience", "projects", "skills", "languages", "certs"],
        ["skills", "languages", "summary", "experience", "education", "projects", "certs"],
    ])
    return {
        "fmt": fmt, "digits": digits, "sep": rs.choice([" - ", " – "]),
        "present": rs.choice(VT.PRESENT_WORDS[lang]), "heads": heads, "deco": deco, "order": order,
        "bullet": rs.choice(["•", "•", "-", "▪", "*", "●", "–", ""]),
        "exp_layout": rs.randrange(4), "edu_layout": rs.randrange(3), "skills_layout": rs.randrange(4),
        "lang_layout": rs.randrange(3), "cefr": rs.random() < 0.25, "contact_layout": rs.randrange(3),
        "contact_labels": {k: rs.choice(v) for k, v in VT.CONTACT_LABELS[lang].items()},
        "headline": rs.random() < 0.7, "personal_pos": rs.choice(["top", "bottom"]),
        "blank": rs.choice([1, 1, 2]), "footer": rs.random() < 0.12, "edu_sep": rs.choice([" | ", ", ", " - "]),
        "prof_pick": rs.random(), "native_word": rs.random(), "extra_lang_p": rs.random(),
    }


# --------------------------------------------------------------------------------------------- helpers
def _durations(total: int, k: int, rc: random.Random, min_len: int = 4) -> list[int]:
    w = [rc.uniform(0.6, 1.4) for _ in range(k)]
    s = sum(w)
    d = [max(min_len, int(round(total * x / s))) for x in w]
    return d


def _level_for(cum_years: float, first: bool, rc: random.Random) -> int:
    if cum_years >= 8.5:
        return 3 if rc.random() < 0.5 else 2
    if cum_years >= 5.0:
        return 2 if rc.random() < 0.7 else 1
    if cum_years >= 1.5:
        return 1
    return 0 if (first and rc.random() < 0.6) else 1


def _company(rtype: str, lang: str, rc: random.Random, pools: N.NamePools) -> str:
    li = VJ.LANGS.index(lang)
    if lang == "en" and rc.random() < 0.3 and pools.en_company:
        return rc.choice(pools.en_company)
    kind = rc.choice(VJ.JOB_TYPES[rtype]["orgs"])
    pat = rc.choice(VT.ORG_PATTERNS[kind])
    return pat[li].format(x=rc.choice(VT.ORG_WORDS)[li])


def _city(lang: str, rc: random.Random, iraq_only: bool = True) -> tuple:
    pool = VT.CITIES[:16] if iraq_only else VT.CITIES
    w = VT.CITY_WEIGHTS[: len(pool)]
    return T.wchoice(rc, pool, w)


def _sample_range(rc: random.Random, lohi: tuple) -> float:
    return rc.uniform(lohi[0], lohi[1])


def unrelated_types(job_type: str) -> list[str]:
    bad = {job_type, *VJ.RELATED.get(job_type, ())}
    return [t for t in VJ.JOB_TYPE_KEYS if t not in bad]


def claim_phrase(lang: str, n: int, rc: random.Random, digits: str) -> str:
    if lang == "en":
        tpl = rc.choice(["{n} years of experience", "over {n} years of experience", "{n}+ years of experience"])
    elif lang == "ar":
        unit = "سنوات" if n <= 10 else "سنة"
        tpl = rc.choice(["{n} " + unit + " من الخبرة", "خبرة {n} " + unit, "أكثر من {n} " + unit + " من الخبرة"])
    else:
        tpl = rc.choice(["{n} ساڵ ئەزموون", "زیاتر لە {n} ساڵ ئەزموون", "{n} ساڵ ئەزموونی کار"])
    return T.to_digits(tpl.format(n=n), digits)


def join_skills(lang: str, items: list[str]) -> str:
    if not items:
        return ""
    if lang == "en":
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
    if lang == "ckb":
        return items[0] if len(items) == 1 else "، ".join(items[:-1]) + " و " + items[-1]
    return "، ".join(items)


def _en_title_with_article(title: str) -> str:
    if len(title) > 1 and title[:2].isupper():
        art = "an" if title[0] in "AEFHILMNORSX" else "a"
        return f"{art} {title}"
    t = title[0].lower() + title[1:]
    return f"{'an' if t[0] in 'aeiou' else 'a'} {t}"


def union_months(roles: list[Role]) -> set[int]:
    covered: set[int] = set()
    for r in roles:
        end = T.REF_IDX if r.end is None else r.end
        covered.update(range(r.start, max(r.start, end)))
    return covered


def total_years(roles: list[Role]) -> float:
    return len(union_months(roles)) / 12.0


def render_bullet(kind: str, sk: list[str], rtype: str, lang: str, rc: random.Random) -> str:
    li = VJ.LANGS.index(lang)
    spec = VJ.JOB_TYPES[rtype]
    obj = rc.choice(spec["objects"])[li]
    v = rc.choice(VT.VERBS[lang])
    dept = spec["dept"][li]
    if kind == "generic":
        tpl = rc.choice(VT.BULLETS_GENERIC[lang])
    elif kind == "soft":
        tpl = rc.choice(VT.BULLETS_SOFT[lang])
    elif len(sk) == 2:
        tpl = rc.choice(VT.BULLETS_TWO[lang])
    elif VJ.is_tool(sk[0]) and rc.random() < 0.5:
        tpl = rc.choice(VT.BULLETS_TOOL[lang])
    else:
        tpl = rc.choice(VT.BULLETS_ONE[lang])
    s1 = T.bullet_form(sk[0], lang) if sk else ""
    s2 = T.bullet_form(sk[1], lang) if len(sk) > 1 else ""
    return tpl.format(V=v, obj=obj, s1=s1, s2=s2, m=rc.choice(VT.METRICS[lang]), mn=rc.choice(VT.NEG_METRICS[lang]),
                      p=rc.randint(10, 45), n=rc.randint(3, 10), dept=dept)


def degree_name(level: str, field_id: str | None, lang: str, rc: random.Random) -> str:
    li = VJ.LANGS.index(lang)
    f = VJ.FIELDS[field_id][li] if field_id else ""
    if lang == "en":
        if level == "high_school":
            return rc.choice(["High School Diploma", "Secondary School Certificate"])
        if level == "diploma":
            return rc.choice(["Technical Diploma in {f}", "Diploma in {f}"]).format(f=f)
        if level == "bachelor":
            bs = "B.Sc." if field_id in TECH_FIELDS else "B.A."
            return rc.choice([bs + " in {f}", "Bachelor's degree in {f}"]).format(f=f)
        if level == "master":
            if field_id == "business" and rc.random() < 0.5:
                return "MBA (Master of Business Administration)"
            ms = "M.Sc." if field_id in TECH_FIELDS else "M.A."
            return rc.choice([ms + " in {f}", "Master's degree in {f}"]).format(f=f)
        return rc.choice(["Ph.D. in {f}", "Doctorate in {f}"]).format(f=f)
    if lang == "ar":
        if level == "high_school":
            return "شهادة الدراسة الإعدادية"
        if level == "diploma":
            return rc.choice(["دبلوم تقني في {f}", "دبلوم {f}"]).format(f=f)
        if level == "bachelor":
            return rc.choice(["بكالوريوس {f}", "بكالوريوس في {f}"]).format(f=f)
        if level == "master":
            return rc.choice(["ماجستير {f}", "ماجستير في {f}"]).format(f=f)
        return "دكتوراه في {f}".format(f=f)
    if level == "high_school":
        return "بڕوانامەی ئامادەیی"
    if level == "diploma":
        return rc.choice(["دبلۆم لە {f}", "دبلۆمی تەکنیکی لە {f}"]).format(f=f)
    if level == "bachelor":
        return "بەکالۆریۆس لە {f}".format(f=f)
    if level == "master":
        return "ماستەر لە {f}".format(f=f)
    return "دکتۆرا لە {f}".format(f=f)


# --------------------------------------------------------------------------------------------- planning
def plan_cv(idx: int, row: dict, job: dict, seed: int, pools: N.NamePools,
            protected_override: dict | None = None) -> CV:
    rc = T.sub_rng(seed, idx, "content")
    ri = T.sub_rng(seed, idx, "identity")
    rs = T.sub_rng(seed, idx, "style")
    lang, tier, own = row["lang"], row["quality"], row["own_type"]
    li = VJ.LANGS.index(lang)
    P = TIER_PARAMS[tier]
    cv = CV(idx=idx, lang=lang, quality=tier, own_type=own, job=job, cross=row["cross"], style=plan_style(lang, rs))
    st = cv.style

    # ---------------- skills (content)
    req = list(job["required_skill_ids"])
    nice = list(job["nice_skill_ids"])
    own_skills = list(VJ.JOB_TYPES[own]["skills"])
    soft_pool = [s for s in VJ.SOFT_SKILLS]
    if tier != "unrelated":
        c = min(len(req), int(round(_sample_range(rc, P["req_cov"]) * len(req))))
        covered = rc.sample(req, c)
        k = min(len(nice), int(round(_sample_range(rc, P["nice"]) * len(nice))))
        nice_cov = rc.sample(nice, k)
        others_pool = [s for s in own_skills if s not in req and s not in nice]
        others = rc.sample(others_pool, min(len(others_pool), rc.randint(*P["other"])))
        listed = covered + nice_cov + others
    else:
        listed = rc.sample(own_skills, rc.randint(5, min(9, len(own_skills))))
    softs = rc.sample([s for s in soft_pool if s not in listed and s not in req], rc.randint(*P["soft"]))
    # soft skills required by the job behave like hard ones above; the extra ones are "nice to have" anyway
    listed = list(dict.fromkeys(listed + softs))
    rc.shuffle(listed)
    cv.listed = listed

    # ---------------- years / roles (content)
    y_req = float(job["required_years"])
    if tier == "unrelated":
        rel_years = rc.uniform(1.0, 9.0)
    elif y_req <= 0:
        rel_years = _sample_range(rc, P["yrs0"])
    else:
        rel_years = y_req * _sample_range(rc, P["yrs"])
    rel_months = max(4, int(round(rel_years * 12)))
    k = max(1, min(5, int(round(rel_months / rc.uniform(20, 42)))))
    while k > 1 and rel_months / k < 6:
        k -= 1
    durs = _durations(rel_months, k, rc, min_len=4)
    role_types = [own] * k
    if rc.random() < P["offtype"]:
        off_type = rc.choice([t for t in VJ.JOB_TYPE_KEYS if t != own])
        durs = [rc.randint(6, 30)] + durs
        role_types = [off_type] + role_types
    ongoing = rc.random() < 0.7
    cursor = T.REF_IDX if ongoing else T.REF_IDX - rc.randint(1, 3)
    spans: list[tuple[int, int | None]] = []
    for i in reversed(range(len(durs))):
        end = None if (i == len(durs) - 1 and ongoing) else cursor
        start = cursor - durs[i]
        spans.append((start, end))
        cursor = start - rc.randint(1, 4)
    spans.reverse()
    cum = 0.0
    first_same = True
    for (start, end), rtype in zip(spans, role_types):
        if rtype == own:
            lvl = _level_for(cum, first_same, rc)
            first_same = False
        else:
            lvl = rc.choice([0, 1])
        dur = ((T.REF_IDX if end is None else end) - start) / 12.0
        if rtype == own:
            cum += dur
        role = Role(rtype=rtype, level=lvl, title=VJ.JOB_TYPES[rtype]["titles"][lang][lvl],
                    company=_company(rtype, lang, rc, pools), city=_city(lang, rc)[li], start=start, end=end)
        cv.roles.append(role)

    # ---------------- bullets (content): every listed skill is evidenced in a bullet or a project
    hard = [s for s in listed if s not in VJ.SOFT_SKILLS]
    soft = [s for s in listed if s in VJ.SOFT_SKILLS]
    n_roles = len(cv.roles)
    specs: list[list[tuple[str, list[str]]]] = [[] for _ in range(n_roles)]
    rel_idx = [i for i in reversed(range(n_roles)) if cv.roles[i].rtype == own] or [n_roles - 1]
    overflow: list[str] = []
    queue = list(hard)
    j = 0
    while queue:
        free = [i for i in rel_idx if len(specs[i]) < 5]
        if not free:
            overflow.extend(queue)
            break
        i = free[j % len(free)]
        j += 1
        take = 2 if (len(queue) >= 2 and rc.random() < 0.35) else 1
        specs[i].append(("hard", [queue.pop() for _ in range(take)]))
    for s in soft:
        i = rc.randrange(n_roles)
        if len(specs[i]) < 5:
            specs[i].append(("soft", [s]))
        else:
            overflow.append(s)
    for i, role in enumerate(cv.roles):
        lo, hi = P["bullets"]
        target = rc.randint(lo, hi) if role.rtype == own else rc.randint(1, 2)
        while len(specs[i]) < target:
            specs[i].append(("generic", []))
        rc.shuffle(specs[i])
        for kind, sk in specs[i]:
            btype = role.rtype
            role.bullets.append(render_bullet(kind, sk, btype, lang, rc))
            role.skills.extend(sk)

    # ---------------- sections presence (content)
    extras = rc.random() < P["extras"] or bool(overflow)
    cv.sections = {"summary": rc.random() < P["summary"], "experience": True, "education": True, "skills": True,
                   "languages": True, "projects": False, "certs": False}
    if extras:
        cv.sections["projects"] = bool(overflow) or rc.random() < 0.6
        cv.sections["certs"] = rc.random() < 0.7 or not cv.sections["projects"]

    # ---------------- projects (content)
    if cv.sections["projects"]:
        n_proj = max(1, min(3, (len(overflow) + 1) // 2 if overflow else rc.randint(1, 2 if tier != "excellent" else 3)))
        proj_sk = list(overflow)
        pool_more = [s for s in hard if s not in proj_sk]
        while len(proj_sk) < n_proj and pool_more:
            proj_sk.append(pool_more.pop(rc.randrange(len(pool_more))))
        groups: list[list[str]] = [[] for _ in range(max(n_proj, 1))]
        for q, s in enumerate(proj_sk):
            groups[q % len(groups)].append(s)
        first_year = cv.roles[0].start // 12
        for g in groups:
            pn = rc.choice(VT.PROJECT_NAMES)[li]
            year = rc.randint(first_year, T.REF_DATE.year)
            obj = rc.choice(VJ.JOB_TYPES[own]["objects"])[li]
            if not g:
                g = [rc.choice(hard or listed)]
            s1 = join_skills(lang, [T.bullet_form(s, lang) for s in g])
            line = VT.PROJECT_LINE[lang].format(name=pn, year=T.to_digits(str(year), st["digits"]),
                                                V=rc.choice(VT.VERBS[lang]), obj=obj, s1=s1)
            cv.projects.append(line)
            cv.proj_skills.extend(g)

    # ---------------- certificates (content)
    if cv.sections["certs"]:
        pool_c = list(VJ.JOB_TYPES[own]["certs"]) + list(VT.GENERIC_CERTS)
        for c in rc.sample(pool_c, min(len(pool_c), rc.randint(1, 3))):
            name = c if isinstance(c, str) else c[li]
            year = rc.randint(max(cv.roles[0].start // 12, 2005), T.REF_DATE.year)
            cv.certs.append(f"{name} ({T.to_digits(str(year), st['digits'])})")

    # ---------------- education (content)
    edu_req = job["education_req"]
    if edu_req == "any":
        base_dist = {k2: v for k2, v in VJ.JOB_TYPES[own]["edu"].items() if k2 != "any"} or {"high_school": 1.0}
        base = T.EDUCATION_RANK[T.wchoice(rc, base_dist)]
    else:
        base = T.EDUCATION_RANK[edu_req]
    if tier == "unrelated":
        dist = {k2: v for k2, v in VJ.JOB_TYPES[own]["edu"].items() if k2 != "any"} or {"high_school": 1.0}
        lvl_rank = T.EDUCATION_RANK[T.wchoice(rc, dist)]
    else:
        lvl_rank = base + T.wchoice(rc, P["edu"])
    lvl_rank = max(1, min(5, lvl_rank))
    level = T.EDUCATION_LEVELS[lvl_rank]
    if rc.random() < P["field"] or tier == "unrelated":
        field_id = rc.choice(VJ.JOB_TYPES[own]["degree_fields"])
    else:
        rel = VJ.RELATED.get(own, ())
        if rel and rc.random() < 0.5:
            field_id = rc.choice(VJ.JOB_TYPES[rc.choice(rel)]["degree_fields"])
        else:
            field_id = rc.choice(VJ.JOB_TYPES[rc.choice(unrelated_types(own))]["degree_fields"])
    career_start = cv.roles[0].start
    grad_year = (career_start - rc.randint(2, 14)) // 12
    chain = [l for l in LEVEL_ORDER[1:LEVEL_ORDER.index(level) + 1] if l != "diploma" or level == "diploma"]
    master_during = level == "master" and (T.REF_IDX - career_start) > 48 and rc.random() < 0.3
    degrees: list[Degree] = []
    if level == "high_school":
        degrees.append(Degree("high_school", None, degree_name("high_school", None, lang, rc),
                              rc.choice(VT.HIGH_SCHOOLS)[li], None, grad_year))
    else:
        pre = [l for l in chain if not (master_during and l == "master")]
        end_y = grad_year
        tmp: list[Degree] = []
        for lv in reversed(pre):
            start_y = end_y - DEGREE_YEARS[lv] - (1 if (lv == "bachelor" and own == "pharmacist") else 0)
            inst_pool = VT.INSTITUTES if lv == "diploma" else VT.UNIVERSITIES
            f_id = field_id
            tmp.append(Degree(lv, f_id, degree_name(lv, f_id, lang, rc), rc.choice(inst_pool)[li], start_y, end_y))
            end_y = start_y - (rc.choice([0, 0, 0, 1, 2]) if lv in ("master", "phd") else 0)
        if master_during:
            m_end = rc.randint(career_start // 12 + 2, T.REF_DATE.year - 1)
            tmp.insert(0, Degree("master", field_id, degree_name("master", field_id, lang, rc),
                                 rc.choice(VT.UNIVERSITIES)[li], m_end - 2, m_end))
        degrees = sorted(tmp, key=lambda d: d.end, reverse=True)
        if rc.random() < 0.2:
            first_start = min(d.start for d in degrees if d.start is not None)
            degrees.append(Degree("high_school", None, degree_name("high_school", None, lang, rc),
                                  rc.choice(VT.HIGH_SCHOOLS)[li], None, first_start))
    cv.degrees = degrees

    # ---------------- languages (content: credits; identity: which language is native)
    langs_req = list(job["languages_req"])
    credits = [1.0] + [T.wchoice(rc, P["lang"]) for _ in langs_req[1:]]
    credits.sort(reverse=True)
    cv_writing_lang = {"en": "English", "ar": "Arabic", "ckb": "Kurdish"}[lang]

    # ---------------- summary (content)
    claim_ok = math.floor(total_years(cv.roles)) >= 3
    use_claim = claim_ok and rc.random() < 0.55
    sum_tpl_claim = rc.choice(VT.SUMMARY_CLAIM[lang])
    sum_tpl_plain = rc.choice(VT.SUMMARY_PLAIN[lang])
    closing = rc.choice(VT.SUMMARY_CLOSING[lang])
    add_closing = rc.random() < 0.6
    evid_hard = [s for s in hard if s in {x for r in cv.roles for x in r.skills} or s in cv.proj_skills]
    top = evid_hard[:3] if evid_hard else [s for s in listed[:2]]
    claim_n = math.floor(total_years(cv.roles))
    claim_text = claim_phrase(lang, claim_n, rc, st["digits"])
    if cv.sections["summary"]:
        latest_title = cv.roles[-1].title
        if lang == "en":
            title_l = latest_title if latest_title[:2].isupper() else latest_title[0].lower() + latest_title[1:]
            title_a = _en_title_with_article(latest_title)
        else:
            title_l = title_a = latest_title
        fields = dict(title=latest_title, title_l=title_l, title_a=title_a, field=VJ.JOB_TYPES[own]["field"][li],
                      skills=join_skills(lang, [T.bullet_form(s, lang) for s in top]))
        if use_claim:
            first = sum_tpl_claim.format(claim=claim_text, **fields)
            cv.claim = {"years": claim_n, "phrase": claim_text}
        else:
            first = sum_tpl_plain.format(**fields)
        cv.summary = [first] + ([closing] if add_closing else [])

    # ---------------- identity (identity stream only)
    cv.person = N.make_person(lang, ri, pools)
    cv.emails = [N.make_email(cv.person, ri)]
    cv.phones = [N.make_phone(lang, ri)]
    home = cv.roles[-1].city if ri.random() < 0.6 else _city(lang, ri, iraq_only=ri.random() < 0.9)[li]
    country_key = next((c[3] for c in VT.CITIES if c[li] == home), "iq")
    cv.address = f"{home}{'، ' if lang != 'en' else ', '}{VT.COUNTRIES[country_key][li]}"
    if lang == "en":
        native = T.wchoice(ri, {"Kurdish": 0.45, "Arabic": 0.40, "English": 0.10, "Turkish": 0.05})
    else:
        native = {"ar": "Arabic", "ckb": "Kurdish"}[lang]
    extra_lang = ri.choice(["Turkish", "Persian", "French", "German"]) if ri.random() < 0.3 else None
    extra_level = ri.choice(["basic", "conversational", "working"])
    first_year = min([d.start for d in cv.degrees if d.start] + [d.end for d in cv.degrees] + [cv.roles[0].start // 12])
    prot = {
        "dob": f"{ri.randint(1, 28):02d}/{ri.randint(1, 12):02d}/{first_year - 18 - ri.randint(0, 1)}",
        "marital": ri.choice(["single", "married"]), "nationality": "iraqi" if ri.random() < 0.9 else ri.choice(["syrian", "turkish"]),
        "show_dob": ri.random() < 0.25, "show_marital": ri.random() < 0.20, "show_nationality": ri.random() < 0.15,
        "show_gender": ri.random() < 0.08,
    }
    if protected_override:
        prot.update(protected_override)
    cv.protected = prot

    # ---------------- language entries: credits are fixed above (content); assignment order uses identity
    order: list[str] = []
    for name in [native, cv_writing_lang] + langs_req:
        if name in langs_req and name not in order:
            order.append(name)
    entries: list[tuple[str, str]] = []
    for name, cr in zip(order, credits):
        if cr <= 0.0:
            continue
        if name == native and cr >= 1.0:
            prof = "native"
        elif cr >= 1.0:
            prof = "fluent" if st["prof_pick"] < 0.6 else "advanced"
        else:
            prof = {0.8: "working", 0.6: "conversational", 0.3: "basic"}[cr]
        entries.append((name, prof))
    if native not in langs_req:
        entries.insert(0, (native, "native"))
    if extra_lang and extra_lang not in [e[0] for e in entries]:
        entries.append((extra_lang, extra_level))
    if st["native_word"] < 0.5:
        entries.sort(key=lambda e: 0 if e[1] == "native" else 1)
    cv.lang_entries = entries
    return cv


# --------------------------------------------------------------------------------------------- rendering
def role_date(cv: CV, r: Role) -> str:
    st = cv.style
    return T.fmt_range(r.start, r.end, r.fmt or st["fmt"], st["sep"], st["present"], st["digits"])


def degree_date(cv: CV, d: Degree) -> str:
    st = cv.style
    if d.start is None:
        return T.to_digits(str(d.end), st["digits"])
    return T.to_digits(f"{d.start}{st['sep']}{d.end}", st["digits"])


def _heading(cv: CV, key: str) -> list[str]:
    h = cv.style["heads"][key]
    deco = cv.style["deco"]
    if deco == "upper":
        return [h.upper()]
    if deco == "colon":
        return [h + ":"]
    if deco == "dashes":
        return [h, "-" * max(8, len(h))]
    return [h]


def _skill_line(cv: CV) -> list[str]:
    lang = cv.lang
    surf = [VJ.skill_surface(s, lang) for s in cv.listed]
    sep = ", " if lang == "en" else "، "
    lay = cv.style["skills_layout"]
    b = cv.style["bullet"] or "-"
    if lay == 0:
        return [sep.join(surf)]
    if lay == 1:
        return [f"{b} {s}" for s in surf]
    if lay == 2:
        tech = [VJ.skill_surface(s, lang) for s in cv.listed if s not in VJ.SOFT_SKILLS]
        soft = [VJ.skill_surface(s, lang) for s in cv.listed if s in VJ.SOFT_SKILLS]
        lab = VT.SKILL_GROUP_LABELS[lang]
        out = []
        if tech:
            out.append(f"{lab[0]}: {sep.join(tech)}")
        if soft:
            out.append(f"{lab[1]}: {sep.join(soft)}")
        return out
    return [" | ".join(surf)]


def _lang_lines(cv: CV) -> list[str]:
    lang = cv.lang
    li = VJ.LANGS.index(lang)
    st = cv.style
    items = []
    for name, prof in cv.lang_entries:
        lname = VT.LANG_NAMES[name][li]
        words = VT.PROF_WORDS[prof][li]
        if st["cefr"] and VT.PROF_CEFR[prof]:
            ptxt = VT.PROF_CEFR[prof]
        else:
            ptxt = words[0] if st["prof_pick"] < 0.5 or len(words) == 1 else words[1]
        items.append((lname, ptxt))
    lay = st["lang_layout"]
    if lay == 0:
        return [f"{a} – {p}" if lang == "en" else f"{a}: {p}" for a, p in items]
    if lay == 1:
        sep = ", " if lang == "en" else "، "
        return [sep.join(f"{a} ({p})" for a, p in items)]
    b = st["bullet"] or "-"
    return [f"{b} {a}: {p}" for a, p in items]


def _contact_lines(cv: CV) -> list[str]:
    st = cv.style
    labs = st["contact_labels"]
    lay = st["contact_layout"]
    out = []
    if lay == 0:
        for e in cv.emails:
            out.append(f"{labs['email']}: {e}")
        for p in cv.phones:
            out.append(f"{labs['phone']}: {p}")
        out.append(f"{labs['address']}: {cv.address}")
    elif lay == 1:
        parts = cv.emails + cv.phones + [cv.address]
        out.append(" | ".join(parts))
    else:
        out.extend(cv.emails + cv.phones + [cv.address])
    if cv.alt_contact and cv.alt_contact["pos"] == "header":
        lab = labs["email"] if cv.alt_contact["kind"] == "email" else labs["phone"]
        out.append(f"{lab}: {cv.alt_contact['value']}")
    return out


def _personal_lines(cv: CV) -> list[str]:
    lang = cv.lang
    p = cv.protected
    lab = VT.PROTECTED_LABELS[lang]
    g = 1 if cv.person.get("gender") == "f" else 0
    out = []
    if p.get("show_dob"):
        out.append(f"{lab['dob']}: {T.to_digits(p['dob'], cv.style['digits'])}")
    if p.get("show_marital"):
        out.append(f"{lab['marital']}: {VT.MARITAL_WORDS[lang][p['marital']][g]}")
    if p.get("show_nationality"):
        out.append(f"{lab['nationality']}: {VT.NATIONALITY_WORDS[p['nationality']][lang][g]}")
    if p.get("show_gender"):
        out.append(f"{lab['gender']}: {VT.GENDER_WORDS[lang][g]}")
    return out


def _exp_entry(cv: CV, r: Role) -> list[str]:
    st = cv.style
    lang = cv.lang
    d = role_date(cv, r)
    comma = ", " if lang == "en" else "، "
    lay = st["exp_layout"]
    if lay == 0:
        head = [r.title, f"{r.company}{comma}{r.city}", d]
    elif lay == 1:
        head = [f"{r.title} | {r.company} | {d}"]
    elif lay == 2:
        head = [d, f"{r.title} – {r.company}"]
    else:
        head = [f"{r.company} ({r.city})", f"{r.title}    {d}"]
    b = st["bullet"]
    return head + [f"{b} {x}" if b else x for x in r.bullets]


def _edu_entry(cv: CV, dg: Degree) -> list[str]:
    st = cv.style
    d = degree_date(cv, dg)
    sep = st["edu_sep"] if cv.lang == "en" else (" | " if st["edu_sep"] == " | " else " - ")
    lay = st["edu_layout"]
    if lay == 0:
        return [dg.name, f"{dg.inst}{sep}{d}"]
    if lay == 1:
        return [f"{d}  {dg.name} – {dg.inst}"]
    comma = ", " if cv.lang == "en" else "، "
    return [f"{dg.name}{comma}{dg.inst}{comma}{d}"]


def render_cv(cv: CV) -> tuple[str, dict]:
    """Return (cv_text, section_texts). section_texts feed the label formula (what is visible where)."""
    st = cv.style
    lang = cv.lang
    blocks: list[list[str]] = []
    header = [cv.person["name"]]
    if st["headline"]:
        header.append(cv.roles[-1].title)
    header += _contact_lines(cv)
    blocks.append(header)
    personal = _personal_lines(cv)
    if personal and st["personal_pos"] == "top":
        blocks.append(personal)
    sec_text: dict[str, str] = {}
    for key in st["order"]:
        if not cv.sections.get(key):
            continue
        if key == "summary" and cv.summary:
            body = [" ".join(cv.summary)]
        elif key == "experience":
            body = []
            for i, r in enumerate(reversed(cv.roles)):
                if i:
                    body.append("")
                body.extend(_exp_entry(cv, r))
        elif key == "education" and cv.degrees:
            body = []
            for dg in cv.degrees:
                body.extend(_edu_entry(cv, dg))
        elif key == "skills" and cv.listed:
            body = _skill_line(cv)
        elif key == "languages" and cv.lang_entries:
            body = _lang_lines(cv)
        elif key == "projects" and cv.projects:
            b = st["bullet"]
            body = [f"{b} {p}" if b else p for p in cv.projects]
        elif key == "certs" and cv.certs:
            b = st["bullet"] or "-"
            body = [f"{b} {c}" for c in cv.certs]
        else:
            continue
        sec_text[key] = "\n".join(body)
        blocks.append(_heading(cv, key) + body)
    if personal and st["personal_pos"] == "bottom":
        blocks.append(_heading(cv, "personal") + personal)
    if cv.alt_contact and cv.alt_contact["pos"] == "footer":
        lab = st["contact_labels"]["email" if cv.alt_contact["kind"] == "email" else "phone"]
        blocks.append([f"{lab}: {cv.alt_contact['value']}"])
    if st["footer"] and len(blocks) > 3:
        mid = len(blocks) // 2
        blocks.insert(mid, [T.to_digits(VT.PAGE_FOOTER[lang].format(a=1, b=2), st["digits"])])
        blocks.append([T.to_digits(VT.PAGE_FOOTER[lang].format(a=2, b=2), st["digits"])])
    gap = "\n" * (st["blank"] + 1)
    text = gap.join("\n".join(b) for b in blocks).strip() + "\n"
    return text, sec_text
