"""Labelled problem injection. Every injected item = {"code","kind","category","severity","detail","evidence"}
(+ "related_evidence" for two-sided date problems). Codes and categories come from app/services/local/types.py.

Evidence is the verbatim text that was inserted / changed (empty only for missing_section and missing_contact,
which remove text). Evidence strings are resolved after all injections, from the final rendered values.
"""
from __future__ import annotations

import math
import random
import re

from . import cv as C
from . import names as N
from . import textkit as T
from . import vocab_jobs as VJ
from . import vocab_text as VT

INJECT_WEIGHTS = {
    "spelling": 14, "grammar": 8, "formatting": 3, "missing_section": 6, "missing_contact": 2, "email_invalid": 5,
    "phone_invalid": 5, "date_overlap": 9, "timeline_gap": 10, "experience_mismatch": 8, "seniority_mismatch": 6,
    "inflated_title": 4, "skill_without_evidence": 9, "degree_dates_impossible": 5, "contact_inconsistent": 5,
    "unrealistic_claim": 5,
}
# order in which chosen codes are applied (date shifts first, text mutations last)
PRIORITY = ["timeline_gap", "date_overlap", "degree_dates_impossible", "seniority_mismatch", "inflated_title",
            "experience_mismatch", "unrealistic_claim", "grammar", "skill_without_evidence", "missing_section",
            "missing_contact", "email_invalid", "phone_invalid", "contact_inconsistent", "spelling", "formatting"]
N_CODES = {1: 0.6, 2: 0.28, 3: 0.12}
CONTACT_CODES = {"email_invalid", "phone_invalid", "contact_inconsistent"}


def _item(code: str, severity: str, detail: str, ref: dict, related: list[dict] | None = None) -> dict:
    kind, category = T.ISSUE_CODES[code]
    return {"code": code, "kind": kind, "category": category, "severity": severity, "detail": detail,
            "_ref": ref, "_related": related or []}


def _lit(s: str) -> dict:
    return {"t": "lit", "s": s}


# --------------------------------------------------------------------------------------------- red flags
def inj_timeline_gap(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    roles = cv.roles
    if len(roles) < 2:
        return []
    i = rc.randrange(len(roles) - 1)
    g = rc.randint(8, 30)
    for r in roles[: i + 1]:
        r.start -= g
        r.end = None if r.end is None else r.end - g
    years = math.ceil(g / 12)
    for d in cv.degrees:
        d.end -= years
        if d.start is not None:
            d.start -= years
    gap = roles[i + 1].start - roles[i].end
    cv.meta["gap_boundary"] = i
    sev = "low" if gap <= 12 else "medium"
    return [_item("timeline_gap", sev, f"Unexplained gap of {gap} months between two consecutive roles",
                  {"t": "role_date", "i": i + 1}, [{"t": "role_date", "i": i}])]


def inj_date_overlap(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    roles = cv.roles
    pairs = [i for i in range(len(roles) - 1) if i != cv.meta.get("gap_boundary")]
    rc.shuffle(pairs)
    for i in pairs:
        a, b = roles[i], roles[i + 1]
        o = rc.randint(4, 14)
        if a.end - o <= a.start + 2:
            o = a.end - a.start - 3
            if o < 4:
                continue
        b.start = a.end - o
        sev = "high" if o >= 12 else "medium"
        return [_item("date_overlap", sev, f"Two roles overlap by {o} months",
                      {"t": "role_date", "i": i + 1}, [{"t": "role_date", "i": i}])]
    return []


def inj_degree_dates(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    cands = [k for k, d in enumerate(cv.degrees) if d.start is not None]
    if not cands:
        return []
    variant = rc.choice(["reverse", "order", "future"])
    levels = {d.level: k for k, d in enumerate(cv.degrees)}
    if variant == "order" and "master" in levels and "bachelor" in levels:
        m, b = cv.degrees[levels["master"]], cv.degrees[levels["bachelor"]]
        m.end = b.start - rc.randint(1, 3)
        m.start = m.end - 2
        return [_item("degree_dates_impossible", "high", "Master's degree completed before the bachelor's degree started",
                      {"t": "degree_date", "i": levels["master"]}, [{"t": "degree_date", "i": levels["bachelor"]}])]
    k = cands[0]
    d = cv.degrees[k]
    if variant == "future":
        # the whole degree lies in the future (an ongoing degree that started before REF_DATE would be plausible)
        dur = d.end - d.start
        d.start = T.REF_DATE.year + rc.randint(1, 3)
        d.end = d.start + dur
        return [_item("degree_dates_impossible", "high", "Degree dated entirely in the future (starts after the CV date)",
                      {"t": "degree_date", "i": k})]
    d.start, d.end = d.end, d.start
    return [_item("degree_dates_impossible", "high", "Degree end year is before its start year",
                  {"t": "degree_date", "i": k})]


def inj_seniority(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    ty = C.total_years(cv.roles)
    if ty >= 2.5:
        return []
    r = cv.roles[-1]
    titles = VJ.JOB_TYPES[r.rtype]["titles"][cv.lang]
    lvl = 2 if VJ.title_has_seniority(titles[2], cv.lang) else 3
    r.title, r.level = titles[lvl], lvl
    return [_item("seniority_mismatch", "medium",
                  f"Senior-level title with only {ty:.1f} years of dated experience", _lit(r.title))]


def inj_inflated(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    ty = C.total_years(cv.roles)
    if not (1.5 <= ty < 6.0):
        return []
    r = cv.roles[-1]
    li = VJ.LANGS.index(cv.lang)
    r.title = rc.choice(VT.INFLATED_TITLES[cv.lang]).format(dept=VJ.JOB_TYPES[r.rtype]["dept"][li])
    r.level = 3
    return [_item("inflated_title", "medium",
                  f"Executive title after {ty:.1f} years of dated experience; duties describe a junior role", _lit(r.title))]


def inj_experience_mismatch(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    if not cv.sections.get("summary") or not cv.summary:
        return []
    ty = C.total_years(cv.roles)
    claimed = max(3, math.floor(ty) + rc.randint(3, 8))
    phrase = C.claim_phrase(cv.lang, claimed, rc, cv.style["digits"])
    if cv.claim and cv.claim["phrase"] in cv.summary[0]:
        cv.summary[0] = cv.summary[0].replace(cv.claim["phrase"], phrase, 1)
    else:
        li = VJ.LANGS.index(cv.lang)
        fld = VJ.JOB_TYPES[cv.own_type]["field"][li]
        if cv.lang == "en":
            phrase = phrase[0].upper() + phrase[1:]
            sent = f"{phrase} in {fld}."
        elif cv.lang == "ar":
            sent = f"لدي {phrase} في مجال {fld}."
        else:
            sent = f"{phrase}م هەیە لە بواری {fld}."
        cv.summary.insert(0, sent)
    cv.claim = {"years": claimed, "phrase": phrase}
    diff = claimed - ty
    sev = "high" if diff >= 5 else "medium"
    return [_item("experience_mismatch", sev,
                  f"Claims {claimed} years of experience but the dated roles add up to {ty:.1f} years", _lit(phrase))]


def inj_unrealistic(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    sent = rc.choice(VT.UNREALISTIC_CLAIMS[cv.lang])
    r = cv.roles[-1]
    r.bullets.insert(rc.randint(0, len(r.bullets)), sent)
    cv.protected_strings.append(sent)
    return [_item("unrealistic_claim", "medium", "Implausible achievement claim", _lit(sent))]


def inj_skill_without_evidence(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    if not cv.sections.get("skills"):
        return []
    lang = cv.lang
    pieces = list(cv.summary) + cv.projects + cv.certs + [d.name for d in cv.degrees]
    for r in cv.roles:
        pieces.append(r.title)
        pieces.append(r.company)
        pieces.extend(r.bullets)
    all_text = "\n".join(pieces)

    def ok(s: str) -> bool:
        return s not in cv.listed and not T.mentions(all_text, VJ.skill_surface(s, lang)) \
            and not T.mentions(all_text, T.bullet_form(s, lang))

    req_missing = [s for s in cv.job["required_skill_ids"] if ok(s)]
    own_missing = [s for s in VJ.JOB_TYPES[cv.own_type]["skills"] if ok(s)]
    cands = req_missing if (req_missing and rc.random() < 0.6) else (own_missing or req_missing)
    if not cands:
        return []
    chosen = rc.sample(cands, min(len(cands), rc.choice([1, 1, 2])))
    items = []
    for s in chosen:
        cv.listed.insert(rc.randint(0, len(cv.listed)), s)
        items.append(_item("skill_without_evidence", "low",
                           "Skill listed without any supporting experience or project",
                           _lit(VJ.skill_surface(s, lang))))
    return items


def inj_contact_inconsistent(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    if not cv.emails and not cv.phones:
        return []
    kind = "email" if rc.random() < 0.5 else "phone"
    pos = rc.choice(["header", "footer"])
    if kind == "email":
        value = N.alt_email(cv.person, ri, cv.emails[0] if cv.emails else "")
    else:
        value = N.make_phone(cv.lang, ri)
        while cv.phones and value == cv.phones[0]:
            value = N.make_phone(cv.lang, ri)
    cv.alt_contact = {"value": value, "kind": kind, "pos": pos}
    return [_item("contact_inconsistent", "low", f"Two different {kind} contacts are given", _lit(value))]


# --------------------------------------------------------------------------------------------- mistakes
def inj_missing_section(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    codes = {i["code"] for i in cv.injected}
    opts = ["education", "skills", "languages"]
    if "skill_without_evidence" in codes:
        opts.remove("skills")
    if "degree_dates_impossible" in codes:
        opts.remove("education")
    opts = [o for o in opts if cv.sections.get(o)]
    if not opts:
        return []
    sec = rc.choice(opts)
    cv.sections[sec] = False
    return [_item("missing_section", "medium", f"Section '{sec}' is missing", _lit(""))]


def inj_missing_contact(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    cv.emails, cv.phones = [], []
    return [_item("missing_contact", "medium", "No e-mail address or phone number", _lit(""))]


def inj_email_invalid(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    if not cv.emails:
        return []
    cv.emails[0] = N.broken_email(cv.emails[0], rc)
    return [_item("email_invalid", "low", "Malformed e-mail address", _lit(cv.emails[0]))]


def inj_phone_invalid(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    if not cv.phones:
        return []
    cv.phones[0] = N.broken_phone(cv.phones[0], rc)
    return [_item("phone_invalid", "low", "Malformed phone number", _lit(cv.phones[0]))]


_WORD_RE = re.compile(r"[A-Za-z]+|[؀-ۿ]+")


def _protected_spans(cv: C.CV, text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for sid in VJ.SKILLS:
        for s in {VJ.skill_surface(sid, cv.lang), T.bullet_form(sid, cv.lang)}:
            spans.extend(T.find_spans(text, s))
    extra = [r.title for r in cv.roles] + [VJ.JOB_TYPES[cv.own_type]["field"][VJ.LANGS.index(cv.lang)]]
    if cv.claim:
        extra.append(cv.claim["phrase"])
    for s in extra:
        spans.extend(T.find_spans(text, s))
    return spans


def _typo(word: str, lang: str, rc: random.Random) -> str:
    if lang == "ckb":
        present = [ch for ch in VT.CKB_LOOKALIKE if ch in word]
        if present:
            ch = rc.choice(present)
            return word.replace(ch, VT.CKB_LOOKALIKE[ch], 1)
    if lang == "ar" and word.endswith("ة"):
        return word[:-1] + "ه"
    inner = [i for i in range(1, len(word) - 2) if word[i] != word[i + 1]]
    if inner and rc.random() < 0.6:
        i = rc.choice(inner)
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    i = rc.randrange(1, len(word) - 1)
    return word[:i] + word[i + 1:]


def inj_spelling(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    lang = cv.lang
    n = rc.choice([1, 1, 2, 3])
    locs: list[tuple[str, int, int]] = [("s", 0, k) for k in range(len(cv.summary))]
    for a, r in enumerate(cv.roles):
        locs.extend(("r", a, b) for b in range(len(r.bullets)))
    rc.shuffle(locs)
    items: list[dict] = []
    min_len = 5 if lang == "en" else 4
    for kind, a, b in locs:
        if len(items) >= n:
            break
        text = cv.summary[b] if kind == "s" else cv.roles[a].bullets[b]
        if any(p in text for p in cv.protected_strings):
            continue
        spans = _protected_spans(cv, text)
        toks = [(m.start(), m.end(), m.group()) for m in _WORD_RE.finditer(text)]
        toks = [t for t in toks if len(t[2]) >= min_len and not any(s < t[1] and t[0] < e for s, e in spans)]
        if lang == "en":
            toks = [t for t in toks if t[2].isascii()]
        if not toks:
            continue
        dict_toks = [t for t in toks if t[2].lower() in VT.MISSPELLINGS_EN] if lang == "en" else []
        s0, e0, w = rc.choice(dict_toks or toks)
        if dict_toks:
            wrong = VT.MISSPELLINGS_EN[w.lower()]
            if w[0].isupper():
                wrong = wrong[0].upper() + wrong[1:]
        else:
            wrong = _typo(w, lang, rc)
        if wrong == w or not wrong:
            continue
        new = text[:s0] + wrong + text[e0:]
        if kind == "s":
            cv.summary[b] = new
        else:
            cv.roles[a].bullets[b] = new
        cv.protected_strings.append(new)
        items.append(_item("spelling", "low", f"Misspelled word ('{w}' -> '{wrong}')", _lit(wrong)))
    return items


def inj_grammar(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    sent = rc.choice(VT.GRAMMAR_ERRORS[cv.lang])
    if cv.sections.get("summary") and cv.summary and rc.random() < 0.6:
        cv.summary.insert(1, sent)
    else:
        r = rc.choice([r for r in cv.roles if r.rtype == cv.own_type] or cv.roles)
        r.bullets.insert(rc.randint(0, len(r.bullets)), sent)
    cv.protected_strings.append(sent)
    return [_item("grammar", "low", "Grammatical error (agreement / verb form)", _lit(sent))]


def inj_formatting(cv: C.CV, rc: random.Random, ri: random.Random) -> list[dict]:
    multi = [k for k, r in enumerate(cv.roles) if len(r.bullets) >= 2]
    if len(cv.roles) >= 2 and (rc.random() < 0.6 or not multi):
        k = rc.randrange(len(cv.roles))
        others = [f for f in T.DATE_FORMATS[cv.lang] if f != cv.style["fmt"]]
        cv.roles[k].fmt = rc.choice(others)
        return [_item("formatting", "low", "Inconsistent date format between roles", {"t": "role_date", "i": k})]
    if not multi:
        return []
    k = rc.choice(multi)
    r = cv.roles[k]
    j = rc.randrange(len(r.bullets) - 1)
    merged = r.bullets[j].rstrip(".") + "." + r.bullets[j + 1]
    r.bullets[j:j + 2] = [merged]
    cv.protected_strings.append(merged)
    return [_item("formatting", "low", "Two bullet points run together without spacing", _lit(merged))]


INJECTORS = {
    "timeline_gap": inj_timeline_gap, "date_overlap": inj_date_overlap, "degree_dates_impossible": inj_degree_dates,
    "seniority_mismatch": inj_seniority, "inflated_title": inj_inflated, "experience_mismatch": inj_experience_mismatch,
    "unrealistic_claim": inj_unrealistic, "grammar": inj_grammar, "skill_without_evidence": inj_skill_without_evidence,
    "missing_section": inj_missing_section, "missing_contact": inj_missing_contact, "email_invalid": inj_email_invalid,
    "phone_invalid": inj_phone_invalid, "contact_inconsistent": inj_contact_inconsistent, "spelling": inj_spelling,
    "formatting": inj_formatting,
}
assert set(INJECTORS) == set(INJECT_WEIGHTS) == set(PRIORITY) == set(T.ISSUE_CODES), "injector table out of sync"


def _applicable(code: str, cv: C.CV, chosen: list[str]) -> bool:
    ty = C.total_years(cv.roles)
    n_roles = len(cv.roles)
    if code == "missing_contact" and CONTACT_CODES & set(chosen):
        return False
    if code in CONTACT_CODES and "missing_contact" in chosen:
        return False
    if {code, *chosen} >= {"seniority_mismatch", "inflated_title"}:
        return False
    if code in ("timeline_gap", "date_overlap"):
        if n_roles < 2:
            return False
        if {code, *chosen} >= {"timeline_gap", "date_overlap"} and n_roles < 3:
            return False
    if code == "seniority_mismatch":
        return ty < 2.5
    if code == "inflated_title":
        return 1.5 <= ty < 6.0
    if code == "experience_mismatch":
        return bool(cv.sections.get("summary") and cv.summary)
    if code == "degree_dates_impossible":
        return any(d.start is not None for d in cv.degrees)
    if code == "skill_without_evidence":
        return bool(cv.sections.get("skills"))
    if code == "formatting":
        return n_roles >= 2 or any(len(r.bullets) >= 2 for r in cv.roles)
    return True


def apply_injections(cv: C.CV, rc: random.Random, ri: random.Random) -> None:
    n = T.wchoice(rc, N_CODES)
    pool = dict(INJECT_WEIGHTS)
    chosen: list[str] = []
    attempts = 0
    while len(chosen) < n and pool and attempts < 40:
        attempts += 1
        code = T.wchoice(rc, pool)
        pool.pop(code)
        if _applicable(code, cv, chosen):
            chosen.append(code)
    chosen.sort(key=PRIORITY.index)
    for code in chosen:
        cv.injected.extend(INJECTORS[code](cv, rc, ri))
    if not cv.injected:
        cv.injected.extend(inj_spelling(cv, rc, ri))


def resolve_evidence(cv: C.CV) -> None:
    """Turn evidence references into the final verbatim strings."""
    def res(ref: dict) -> str:
        if ref["t"] == "lit":
            return ref["s"]
        if ref["t"] == "role_date":
            return C.role_date(cv, cv.roles[ref["i"]])
        if ref["t"] == "degree_date":
            return C.degree_date(cv, cv.degrees[ref["i"]])
        raise ValueError(ref)

    for it in cv.injected:
        it["evidence"] = res(it.pop("_ref"))
        rel = [res(r) for r in it.pop("_related")]
        if rel:
            it["related_evidence"] = rel
