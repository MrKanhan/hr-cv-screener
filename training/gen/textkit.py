"""Shared helpers: project constants, deterministic RNG streams, digits, dates, skill matching, self-checks."""
from __future__ import annotations

import hashlib
import importlib.util
import random
import re
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path

from . import vocab_jobs as VJ
from . import vocab_text as VT

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Reference date of the dataset: "Present" = this month; true_years / gaps are computed against it.
# train.py / the checker must use today=REF_DATE when re-analysing these CVs.
REF_DATE = date(2026, 12, 1)
REF_IDX = REF_DATE.year * 12 + (REF_DATE.month - 1)   # month index (year*12 + month0)


def _load_module(rel_path: str, name: str):
    """Load a stdlib-only foundation module by file path (avoids importing the Flask app package)."""
    full = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, full)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, mod)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


_types = _load_module("app/services/local/types.py", "_hrcv_local_types")
_consts = _load_module("app/constants.py", "_hrcv_constants")
ISSUE_CODES: dict[str, tuple[str, str]] = _types.ISSUE_CODES
DEFAULT_WEIGHTS: dict[str, int] = dict(_consts.DEFAULT_WEIGHTS)
EDUCATION_LEVELS: tuple[str, ...] = tuple(_consts.EDUCATION_LEVELS)
EDUCATION_RANK: dict[str, int] = dict(_consts.EDUCATION_RANK)
RECOMMENDATIONS: tuple[str, ...] = tuple(_consts.RECOMMENDATIONS)
SCORE_KEYS: tuple[str, ...] = tuple(_consts.SCORE_KEYS)
EMPLOYMENT_TYPES: tuple[str, ...] = tuple(_consts.EMPLOYMENT_TYPES)


# --------------------------------------------------------------------------------------------- RNG
def sub_rng(seed: int, idx: int | str, stream: str) -> random.Random:
    """Independent, process-stable RNG for (seed, item, stream). Never uses Python's salted hash()."""
    h = hashlib.sha256(f"{seed}|{idx}|{stream}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(h[:8], "big"))


def wchoice(rng: random.Random, options: dict | list, weights: list | None = None):
    """Weighted choice from {value: weight} or (list, weights). Dict order is insertion order (stable)."""
    if isinstance(options, dict):
        keys = list(options.keys())
        return rng.choices(keys, weights=[options[k] for k in keys], k=1)[0]
    return rng.choices(options, weights=weights, k=1)[0]


# --------------------------------------------------------------------------------------------- digits & dates
_TO_AR = str.maketrans("0123456789", VT.DIGITS_AR)
_TO_FA = str.maketrans("0123456789", VT.DIGITS_FA)


def to_digits(text: str, style: str) -> str:
    if style == "ar":
        return text.translate(_TO_AR)
    if style == "fa":
        return text.translate(_TO_FA)
    return text


def fmt_month(idx: int, fmt: str) -> str:
    y, m = divmod(idx, 12)
    if fmt == "mon_short":
        return f"{VT.MONTHS_EN_SHORT[m]} {y}"
    if fmt == "mon_long":
        return f"{VT.MONTHS_EN_LONG[m]} {y}"
    if fmt == "mm/yyyy":
        return f"{m + 1:02d}/{y}"
    if fmt == "yyyy/mm":
        return f"{y}/{m + 1:02d}"
    if fmt == "ar_levant":
        return f"{VT.MONTHS_AR_LEVANT[m]} {y}"
    if fmt == "ar_eg":
        return f"{VT.MONTHS_AR_EG[m]} {y}"
    if fmt == "ckb_month":
        return f"{VT.MONTHS_CKB[m]} {y}"
    raise ValueError(fmt)


def fmt_range(start: int, end: int | None, fmt: str, sep: str, present: str, digits: str) -> str:
    right = present if end is None else fmt_month(end, fmt)
    return to_digits(f"{fmt_month(start, fmt)}{sep}{right}", digits)


DATE_FORMATS = {
    "en": {"mon_short": 4, "mon_long": 2, "mm/yyyy": 2, "yyyy/mm": 1},
    "ar": {"ar_levant": 4, "ar_eg": 2, "mm/yyyy": 2, "yyyy/mm": 1},
    "ckb": {"ckb_month": 4, "mm/yyyy": 2, "yyyy/mm": 1},
}
DIGIT_STYLES = {"en": {"latin": 1}, "ar": {"latin": 6, "ar": 4}, "ckb": {"latin": 55, "ar": 25, "fa": 20}}


# --------------------------------------------------------------------------------------------- skill matching
_LATIN_RE = re.compile(r"[A-Za-z]")


@lru_cache(maxsize=4096)
def _surface_re(surface: str):
    if _LATIN_RE.search(surface):
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(surface) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    return None


def mentions(text: str, surface: str) -> bool:
    """Is `surface` visible in `text`? Latin: case-insensitive, word-bounded. Arabic script: substring."""
    rx = _surface_re(surface)
    if rx is not None:
        return rx.search(text) is not None
    return surface in text


def find_spans(text: str, surface: str) -> list[tuple[int, int]]:
    rx = _surface_re(surface)
    if rx is not None:
        return [m.span() for m in rx.finditer(text)]
    spans, start = [], 0
    while True:
        i = text.find(surface, start)
        if i < 0:
            return spans
        spans.append((i, i + len(surface)))
        start = i + 1


def bullet_form(skill_id: str, lang: str) -> str:
    """Surface used inside a sentence: English non-tool skills are lower-cased ("financial reporting")."""
    s = VJ.skill_surface(skill_id, lang)
    if lang == "en" and not VJ.is_tool(skill_id) and len(s) > 1 and s[1].islower():
        return s[0].lower() + s[1:]
    return s


# --------------------------------------------------------------------------------------------- banned words
_TOKEN_RE = re.compile(r"[A-Za-z_]+|[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿‌]+")


def banned_hits(text: str) -> list[str]:
    """Label words (quality / recommendation values) that appear as tokens in `text` (any of the 3 languages)."""
    hits = []
    low = text.lower()
    for w in VT.BANNED_WORDS["en"]:
        if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            hits.append(w)
    if "strong hire" in low:
        hits.append("strong hire")
    tokens = set(_TOKEN_RE.findall(text))
    ar_banned = set(VT.BANNED_WORDS["ar"])
    ckb_banned = set(VT.BANNED_WORDS["ckb"])
    for t in tokens:
        cands = {t}
        for p in ("وال", "بال", "ال", "و", "ب"):
            if t.startswith(p) and len(t) > len(p) + 2:
                cands.add(t[len(p):])
        if cands & ar_banned or t in ckb_banned:
            hits.append(t)
    for frag in ("نایاب", "مامناوەند", "لاواز"):
        if frag in text:
            hits.append(frag)
    return hits


# --------------------------------------------------------------------------------------------- transliteration
_AR_MAP = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h", "خ": "kh", "د": "d",
    "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh",
    "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a",
    "ئ": "e", "ؤ": "o", "ء": "", "پ": "p", "چ": "ch", "ژ": "zh", "گ": "g", "ڤ": "v", "ک": "k", "ی": "y",
}
_VOWELS = set("aeiou")


def translit_ar(word: str) -> str:
    """Rough Arabic-script -> ASCII transliteration for fake e-mail handles (not linguistically exact)."""
    word = word.strip()
    if word.startswith("ال"):
        word = word[2:]
        prefix = "al"
    else:
        prefix = ""
    res_chars = ""
    n = len(word)
    for i, ch in enumerate(word):
        if ch in "وي" and 0 < i < n - 1:
            piece = "u" if ch == "و" else "i"
        elif ch == "ي" and i == n - 1:
            piece = "i"
        else:
            piece = _AR_MAP.get(ch, "")
        if not piece:
            continue
        # insert a vowel between consonant clusters ("mhmd" -> "mahmad")
        if res_chars and piece[0] not in _VOWELS and not (set(res_chars[-2:]) & _VOWELS):
            res_chars += "a"
        res_chars += piece
    res = prefix + res_chars
    res = re.sub(r"[^a-z]", "", res.lower())
    return res or "user"


# --------------------------------------------------------------------------------------------- self-check
def _all_vocab_texts(lang: str) -> list[str]:
    """Every fixed text fragment that can end up in the experience / projects / skills sections of a CV."""
    li = VJ.LANGS.index(lang)
    texts: list[str] = []
    dummy = "QQQ"
    for t, spec in VJ.JOB_TYPES.items():
        texts.extend(spec["titles"][lang])
        texts.append(spec["dept"][li])
        texts.append(spec["field"][li])
        for obj in spec["objects"]:
            o = obj[li]
            texts.append(o)
            for v in VT.VERBS[lang]:
                for tpl in VT.BULLETS_GENERIC[lang]:
                    texts.append(tpl.format(V=v, obj=o, dept=spec["dept"][li]))
                for group in (VT.BULLETS_TOOL, VT.BULLETS_ONE, VT.BULLETS_TWO, VT.BULLETS_SOFT):
                    for tpl in group[lang]:
                        for m in VT.METRICS[lang][:2]:
                            texts.append(tpl.format(V=v, obj=o, s1=dummy, s2=dummy, m=m, mn=VT.NEG_METRICS[lang][0],
                                                    p=10, n=5, dept=spec["dept"][li]))
                for pn in VT.PROJECT_NAMES:
                    texts.append(VT.PROJECT_LINE[lang].format(name=pn[li], year=2020, V=v, obj=o, s1=dummy))
        for tpl in VT.INFLATED_TITLES[lang]:
            texts.append(tpl.format(dept=spec["dept"][li]))
    for group in (VT.BULLETS_ONE, VT.BULLETS_TWO):
        for tpl in group[lang]:
            for mn in VT.NEG_METRICS[lang]:
                for m in VT.METRICS[lang]:
                    texts.append(tpl.format(V="", obj="", s1=dummy, s2=dummy, m=m, mn=mn, p=10, n=5, dept=""))
    texts.extend(VT.GRAMMAR_ERRORS[lang])
    texts.extend(VT.UNREALISTIC_CLAIMS[lang])
    for c in VT.CITIES:
        texts.append(c[li])
    for kind in VT.ORG_PATTERNS.values():
        for pat in kind:
            for w in VT.ORG_WORDS:
                texts.append(pat[li].format(x=w[li]))
    for name_list in VT.HEADINGS[lang].values():
        texts.extend(name_list)
    return texts


def vocab_self_check() -> list[str]:
    """Return a list of conflicts (empty = OK): skill surfaces that collide with each other or with template text,
    and label words inside any template."""
    problems: list[str] = []
    for lang in VJ.LANGS:
        surfaces = {sid: VJ.skill_surface(sid, lang) for sid in VJ.SKILLS}
        bforms = {sid: bullet_form(sid, lang) for sid in VJ.SKILLS}
        for a, sa in surfaces.items():
            for b, sb in surfaces.items():
                if a != b and mentions(sb, sa):
                    problems.append(f"[{lang}] skill '{a}' ({sa}) is inside skill '{b}' ({sb})")
        texts = list(dict.fromkeys(_all_vocab_texts(lang)))
        # search the joined texts first (newlines keep word boundaries) and only scan single texts on a hit;
        # a plain case-insensitive substring test is a cheap necessary condition for a regex match
        blob = "\n".join(texts)
        blob_low = blob.lower()
        for sid, s in surfaces.items():
            if s.lower() not in blob_low and bforms[sid].lower() not in blob_low:
                continue
            if mentions(blob, s) or mentions(blob, bforms[sid]):
                for text in texts:
                    if mentions(text, s) or mentions(text, bforms[sid]):
                        problems.append(f"[{lang}] template text mentions skill '{sid}': {text!r}")
        if banned_hits(blob):
            for text in texts:
                hits = banned_hits(text)
                if hits:
                    problems.append(f"[{lang}] label word {hits} in template: {text!r}")
    # every job type needs >= 8 non-soft skills, known skill ids / fields and 4 titles per language
    for t, spec in VJ.JOB_TYPES.items():
        hard = [s for s in spec["skills"] if s not in VJ.SOFT_SKILLS]
        if len(hard) < 8:
            problems.append(f"job type {t} has only {len(hard)} skills")
        for sid in spec["skills"]:
            if sid not in VJ.SKILLS:
                problems.append(f"job type {t} references unknown skill {sid}")
        for f in spec["degree_fields"]:
            if f not in VJ.FIELDS:
                problems.append(f"job type {t} references unknown field {f}")
        for lang in VJ.LANGS:
            titles = spec["titles"][lang]
            if len(titles) != 4:
                problems.append(f"{t}/{lang}: need 4 titles")
            for lvl in (0, 1):
                if VJ.title_has_seniority(titles[lvl], lang):
                    problems.append(f"{t}/{lang}: level-{lvl} title has a seniority word: {titles[lvl]}")
            if not VJ.title_has_seniority(titles[3], lang):
                problems.append(f"{t}/{lang}: lead title lacks a seniority word: {titles[3]}")
    # dedupe while keeping order
    seen, out = set(), []
    for p in problems:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out
