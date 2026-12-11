"""Rule-based CV checker (no AI): finds mistakes and "possible inconsistencies to verify" with plain code.

`run_checks(cv_text, job, today)` returns a `CheckerReport` with language-neutral `Finding`s (rendered into
en/ar/ckb text by messages.py). Pure function: no network, no globals besides lazily loaded word lists; `today` is
injected so results are reproducible.

Fairness: lines about birth date, age, marital status, nationality, religion, gender, ... are dropped before any
other processing (see dates._PROTECTED_*), so no finding can ever be based on them. Every red-flag Finding carries a
non-empty evidence_quote that is a verbatim substring of the CV text.
"""
from __future__ import annotations

import re
from datetime import date

from .dates import (Line, Span, extract_spans, fold, fold_pattern as _fp, month_index, normalize_digits,
                    prepare_lines, span_to_range)
from .spell import check_grammar, check_spelling
from .types import ISSUE_CODES, CheckerReport, Finding

__all__ = ["run_checks", "summarize_report", "validate_email", "validate_phone", "SUMMARY_KEYS"]

SEV_RANK = {"low": 1, "medium": 2, "high": 3}

# thresholds (months / years)
OVERLAP_MIN_MONTHS = 2          # "> 1 month" of definite overlap
GAP_MIN_MONTHS = 7              # "> 6 months" of definite gap
SENIOR_MIN_YEARS = 3.0
DIRECTOR_MIN_YEARS = 5.0
EXEC_MAX_YEARS = 6.0             # executive / head-of-unit titles below this career length -> inflated_title

# ----------------------------------------------------------------------------------------------------------------
# Contact information
# ----------------------------------------------------------------------------------------------------------------
_EMAIL_TOKEN_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9._%+\-@]*(?:,[A-Za-z]{2,6}(?![A-Za-z0-9]))?")
# "name @domain.com" (space before @)
_EMAIL_SPACED_RE = re.compile(r"(?<![\w.@])@(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,24}(?![\w.])")
# "name.surname.gmail.com" (the @ is missing): only well-known mail / example domains, never URLs
_EMAIL_NO_AT_RE = re.compile(
    r"(?<![\w.@/:])(?!www\.)[A-Za-z0-9_%+\-]+(?:\.[A-Za-z0-9_%+\-]+)*\."
    r"(?:gmail|googlemail|yahoo|hotmail|outlook|live|icloud|aol|proton|protonmail|yandex|mail|inbox|example)"
    r"\.(?:com|net|org|test|example|co\.uk|iq)(?![\w.@/])"
)
_EMAIL_OK_RE = re.compile(
    r"[A-Za-z0-9_%+\-]+(?:\.[A-Za-z0-9_%+\-]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}"
)
_SEG_SPLIT_RE = re.compile(r"[|•·▪●\t]|\s{3,}")
_EMAIL_LABEL_RE = re.compile(_fp(
    r"^\s*(?:e-?\s?mail(?:\s+address)?|mail|البريد\s+الإلكتروني|البريد\s+الالكتروني|البريد|الإيميل|الايميل|إيميل"
    r"|ايميل|ئیمەیڵ|ئیمەیل|ئیمێڵ|ئیمەیڵی|ئیمەیلی|پۆستی\s+ئەلیکترۆنی|پۆستی\s+ئەلکترۆنی)(?![a-z])\s*[:\-]?"
))
_PHONE_LABEL_RE = re.compile(_fp(
    r"^\s*(?:phone(?:\s+(?:no|number))?|tel(?:ephone)?|mobile(?:\s+(?:no|number))?|mob|cell(?:phone)?|whats?app"
    r"|contact\s+(?:no|number)|رقم\s+الهاتف|الهاتف|هاتف|رقم\s+الجوال|الجوال|جوال|رقم\s+الموبايل|الموبايل|موبايل"
    r"|تلفون|ژمارەی\s+مۆبایل|ژمارەی\s+تەلەفۆن|ژمارەی\s+پەیوەندی|مۆبایل|تەلەفۆن|ژمارە)(?![a-z])\.?\s*[:\-]?"
))
_LETTER_RUN_RE = re.compile(r"[A-Za-zء-يٱ-ۓە]{2,}")
_D = r"[\d٠-٩۰-۹]"
_DO = r"[\d٠-٩۰-۹Oo]"            # a digit, or the letter O typed instead of a zero
_PHONE_INTL_RE = re.compile(
    r"(?<![\w+])\(?(?:\+|00)\s?" + _D + r"(?:[\s\-.()]{0,3}" + _D + r"){6,20}(?!" + _D + ")"
)
_PHONE_IQ_RE = re.compile(
    r"(?<![\d٠-٩۰-۹+])[0٠۰][7٧۷]" + _D + r"{2}(?:[\s\-.]?" + _D + r"){4,14}(?!" + _D + ")"
)
# phone-like runs with a letter O inside the digits ("+964 750 1O3 4567", "0750O234567")
_PHONE_O_RE = re.compile(
    r"(?<![\w+])\(?(?:\+|00|0)" + _DO + r"(?:[\s\-.()]{0,3}" + _DO + r"){7,16}(?![\w])"
)
# a header/contact segment that is nothing but a (too short) number: "0750 12"
_PHONE_BARE_RE = re.compile(r"^\(?(?:\+|00|0)[\d٠-٩۰-۹][\d٠-٩۰-۹\s\-.()]{2,}$")
_HOST_PREFIXES = {"www", "mail", "outlook", "blog", "portfolio", "login", "accounts", "drive", "docs", "web", "app"}
_DATE_LIKE_RE = re.compile(r"(?:19|20)\d\d\s*[-–/]\s*(?:19|20)?\d\d")
_NON_DIGIT_RE = re.compile(r"\D")
_VALUE_STRIP = " ,;:/-–‎‏‪‫‬‭‮⁦⁧⁨⁩؜"
_ALPHA_IN_PHONE_RE = re.compile(r"[A-Za-zء-يٱ-ۓە]")
_EXT_RE = re.compile(r"(?i)\bext\.?|\bx(?=\s*\d)")


def validate_email(value: str) -> bool:
    v = (value or "").strip()
    return bool(_EMAIL_OK_RE.fullmatch(v)) and ".." not in v


def validate_phone(value: str) -> bool:
    """Iraqi (+964 7XX XXX XXXX, 07XX XXX XXXX, landlines) and general international/local formats."""
    s = normalize_digits(value or "").strip()
    if not s or _ALPHA_IN_PHONE_RE.search(_EXT_RE.sub("", s)):
        return False
    intl = s.startswith("+")
    d = _NON_DIGIT_RE.sub("", s)
    if d.startswith("00"):
        intl, d = True, d[2:]
    if intl or (d.startswith("964") and len(d) >= 11):
        if d.startswith("964"):
            nsn = d[3:]
            if nsn.startswith("7"):
                return len(nsn) == 10
            if nsn.startswith("07"):
                return len(nsn) == 11          # common "+964 0750 ..." style
            if nsn.startswith("0"):
                return 9 <= len(nsn) <= 10
            return 8 <= len(nsn) <= 9
        return 8 <= len(d) <= 15
    if d.startswith("07"):
        return len(d) == 11
    if d.startswith("0"):
        return 9 <= len(d) <= 11
    return 7 <= len(d) <= 12


def _canon_phone(value: str) -> str:
    d = _NON_DIGIT_RE.sub("", normalize_digits(value))
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("964"):
        d = d[3:]
    return d.lstrip("0")[-10:]


def _label_value(seg: str) -> str:
    """Value after a label ("Phone: +964 ..." / "البريد الإلكتروني: x@y")."""
    i = seg.find(":")
    if i >= 0:
        return seg[i + 1:].strip(_VALUE_STRIP)
    m = re.match(r"(?i)\s*(?:e-?\s?mail(?:\s+address)?|phone(?:\s+(?:no|number))?|tel(?:ephone)?|mobile|mob|cell)"
                 r"\.?\s*[\-–]?\s*", seg)
    if m:
        return seg[m.end():].strip(_VALUE_STRIP)
    for k, ch in enumerate(seg):                 # Arabic/Kurdish label without a colon
        if ch.isascii() and (ch.isalnum() or ch == "+") or "٠" <= ch <= "٩" or "۰" <= ch <= "۹":
            return seg[k:].strip(_VALUE_STRIP)
    return ""


def _contacts(lines: list[Line]):
    emails: list[tuple[str, Line]] = []
    bad_emails: list[tuple[str, Line]] = []
    phones: list[tuple[str, str, Line]] = []
    bad_phones: list[tuple[str, Line]] = []
    seen_email: set[str] = set()
    seen_phone: set[str] = set()
    for ln in lines:
        if ln.blank or ln.protected:
            continue
        text = ln.text
        contactish = ln.contact or ln.section in ("header", "contact", "personal")
        if "@" in text:
            for m in _EMAIL_TOKEN_RE.finditer(text):
                tok = m.group(0).rstrip(".-;:")
                if "@" not in tok or tok.startswith("@"):
                    continue
                key = tok.lower()
                if key in seen_email:
                    continue
                seen_email.add(key)
                (emails if validate_email(tok) else bad_emails).append((tok, ln))
            if contactish:
                for m in _EMAIL_SPACED_RE.finditer(text):
                    if m.start() == 0 or text[m.start() - 1] != " " or not text[:m.start()].strip():
                        continue
                    seg_start = max(text.rfind(sep, 0, m.start()) for sep in ("|", ":", "\t", "•", "·")) + 1
                    val = text[seg_start:m.end()].strip(_VALUE_STRIP)
                    if not val or len(val.split()) > 4 or val.lower() in seen_email:
                        continue
                    seen_email.add(val.lower())
                    bad_emails.append((val, ln))
        if contactish and "." in text:
            for m in _EMAIL_NO_AT_RE.finditer(text):
                val = m.group(0)
                if val.split(".", 1)[0].lower() in _HOST_PREFIXES:
                    continue
                if val.count(".") >= 2 and val.lower() not in seen_email:
                    seen_email.add(val.lower())
                    bad_emails.append((val, ln))
        if contactish:
            for seg in _SEG_SPLIT_RE.split(text):
                if not seg.strip():
                    continue
                fseg = fold(seg)
                if "@" not in seg and _EMAIL_LABEL_RE.match(fseg):
                    left = seg.split(":", 1)[0] if ":" in seg else ""
                    val = _label_value(seg)
                    if left and _EMAIL_LABEL_RE.sub("", fold(left)).strip() == "" \
                            and val and " " not in val.strip() and any(ch.isalpha() for ch in val) \
                            and len(val) <= 60 and val.lower() not in seen_email \
                            and not any(val.lower() in e.lower() or e.lower() in val.lower() for e, _ in bad_emails):
                        seen_email.add(val.lower())
                        bad_emails.append((val, ln))
                    continue
                bare = seg.strip(_VALUE_STRIP + " ")
                if _PHONE_BARE_RE.match(normalize_digits(bare)) and not _DATE_LIKE_RE.search(normalize_digits(bare)):
                    nd = len(_NON_DIGIT_RE.sub("", normalize_digits(bare)))
                    canon = _canon_phone(bare)
                    if 5 <= nd and canon not in seen_phone and not validate_phone(bare):
                        if not (_PHONE_INTL_RE.search(bare) or _PHONE_IQ_RE.search(bare)):
                            seen_phone.add(canon)
                            bad_phones.append((bare, ln))
                            continue
                if _PHONE_LABEL_RE.match(fseg):
                    val = _label_value(seg)
                    if not val:
                        continue
                    cand = _LETTER_RUN_RE.split(val, 1)[0].strip(_VALUE_STRIP)
                    if not any(ch.isdigit() for ch in cand):
                        continue
                    canon = _canon_phone(cand)
                    if canon in seen_phone:
                        continue
                    seen_phone.add(canon)
                    if validate_phone(cand):
                        phones.append((cand, canon, ln))
                    else:
                        bad_phones.append((cand, ln))
        if contactish or ln.idx < 15:
            taken: list[tuple[int, int]] = []
            if contactish and ("O" in text or "o" in text):
                for m in _PHONE_O_RE.finditer(text):
                    cand = m.group(0).strip(" -.()")
                    if not re.search(r"[\d)][\s\-.()]{0,2}[Oo]|[Oo][\s\-.()]{0,2}[\d(]", cand) or len(_NON_DIGIT_RE.sub("", cand)) < 7:
                        continue
                    taken.append(m.span())
                    key = cand.lower()
                    dup = any(l is ln and (cand in v or v in cand) for v, l in bad_phones)
                    if key not in seen_phone and not dup:
                        seen_phone.add(key)
                        bad_phones.append((cand, ln))
            for rx in (_PHONE_INTL_RE, _PHONE_IQ_RE):
                for m in rx.finditer(text):
                    if any(a <= m.start() < b or m.start() <= a < m.end() for a, b in taken):
                        continue
                    taken.append(m.span())
                    cand = m.group(0).strip(" -.()")
                    if cand.startswith("+") and m.group(0).startswith("("):
                        cand = m.group(0).strip(" -.")
                        if cand.count("(") != cand.count(")"):
                            cand = cand.strip("()")
                    canon = _canon_phone(cand)
                    if len(canon) < 6 or canon in seen_phone:
                        continue
                    seen_phone.add(canon)
                    if validate_phone(cand):
                        phones.append((cand, canon, ln))
                    else:
                        bad_phones.append((cand, ln))
    return emails, bad_emails, phones, bad_phones


# ----------------------------------------------------------------------------------------------------------------
# Claimed years of experience
# ----------------------------------------------------------------------------------------------------------------
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
            "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20}
_AR_WORDNUM = {fold(k): v for k, v in {
    "واحدة": 1, "واحد": 1, "سنتين": 2, "سنتان": 2, "عامين": 2, "عامان": 2, "ثلاثة": 3, "ثلاث": 3, "أربعة": 4,
    "أربع": 4, "خمسة": 5, "خمس": 5, "ستة": 6, "ست": 6, "سبعة": 7, "سبع": 7, "ثمانية": 8, "ثماني": 8, "ثمان": 8,
    "تسعة": 9, "تسع": 9, "عشرة": 10, "عشر": 10}.items()}
_AR_DUAL = {fold("سنتين"), fold("سنتان"), fold("عامين"), fold("عامان")}

_EXP_WORD = r"(?:experience|experiance|experince|expereince|exprience|expirience)"
_NUM_EN = r"(?P<n>\d{1,2}(?:\.\d)?|" + "|".join(sorted(_WORDNUM, key=len, reverse=True)) + r")"
_CLAIM_EN = [
    re.compile(r"(?<![\w.])" + _NUM_EN + r"\s*\+?\s*(?:plus\s+)?(?:years?|yrs?)(?:['’]s?)?\s+(?:of\s+)?"
               r"(?P<mid>(?:[a-z0-9.#+/&\-]+\s+){0,4}?)" + _EXP_WORD + r"(?![a-z])"
               r"(?:\s+(?:in|with|as|on)\s+(?P<post>[a-z0-9.#+/\-]+(?:\s+[a-z0-9.#+/\-]+)?))?"),
    re.compile(_EXP_WORD + r"\s*(?:of|:|-)?\s*(?:over|more\s+than|about|around|nearly|almost|approximately|approx\.?"
               r"|of)?\s*" + _NUM_EN.replace("(?P<n>", r"(?P<n>(?<![\w.])") + r"\s*\+?\s*(?:years?|yrs?)(?![a-z])"),
    re.compile(r"years\s+of\s+" + _EXP_WORD + r"\s*[:\-]\s*" + _NUM_EN + r"(?![\d.])"),
]
_NUM_AR = (r"(?P<n>(?<![\w.])\d{1,2}(?:\.\d)?|(?<!\w)(?:" + "|".join(sorted(_AR_WORDNUM, key=len, reverse=True))
           + r"))")
_YRS_AR = _fp(r"(?:سنوات|سنة|سنين|أعوام|عاما|عام)")
_CLAIM_AR = [
    re.compile(_fp(r"خبر(?:ة|ات)\s+(?:عملية\s+|مهنية\s+|طويلة\s+|واسعة\s+|عمل\s+)?"
                   r"(?:(?:تزيد|تمتد|تصل)\s+(?:عن|على|الى|إلى|ل)\s+|(?:أكثر|لأكثر|اكثر)\s+من\s+|لمدة\s+|مدتها\s+"
                   r"|حوالي\s+|نحو\s+|قرابة\s+|تقارب\s+|:\s*)?") + _NUM_AR + r"(?:\s*\+)?(?:\s*(?P<u>" + _YRS_AR + r"))?"),
    re.compile(_NUM_AR + r"\s*\+?\s*(?P<u>" + _YRS_AR + r")?\s*" + _fp(r"(?:من\s+)?(?:ال)?خبر")),
    re.compile(_fp(r"(?:عدد\s+)?سنوات\s+(?:ال)?خبرة\s*[:\-]?\s*") + _NUM_AR),
]
_CLAIM_CKB = [
    re.compile(r"(?P<n>(?<![\w.])\d{1,2}(?:\.\d)?)\s*\+?\s*" + _fp(r"ساڵ(?:ە|ی|ان)?\s+(?:لە\s+)?(?:زیاتر\s+)?"
                                                                    r"(?:ئە?زمو+ن|کارکردن)")),
    re.compile(_fp(r"ئە?زمو+نی?\s+(?:کاری?\s+|کارکردنی?\s+)?(?:زیاتر\s+لە\s+|نزیکەی\s+|بە\s+)?")
               + r"(?P<n>(?<![\w.])\d{1,2}(?:\.\d)?)\s*\+?\s*" + _fp(r"ساڵ")),
]
_CLAIM_PREFILTER_RE = re.compile(_fp(r"exp|خبر|زمو|ساڵ"))

# Technologies with a well-known first public release (for "N years of X" claims longer than X exists)
_TECH_SINCE = {
    "kubernetes": 2014, "k8s": 2014, "docker": 2013, "react": 2013, "reactjs": 2013, "react.js": 2013,
    "react native": 2015, "flutter": 2017, "swiftui": 2019, "kotlin": 2016, "typescript": 2012, "angular": 2016,
    "vue": 2014, "vue.js": 2014, "vuejs": 2014, "svelte": 2016, "next.js": 2016, "nextjs": 2016,
    "tensorflow": 2015, "pytorch": 2016, "fastapi": 2018, "terraform": 2014, "graphql": 2015, "rust": 2015,
    "golang": 2012, "power bi": 2015, "powerbi": 2015, "figma": 2016, "tailwind": 2017, "tailwindcss": 2017,
    "chatgpt": 2022, "langchain": 2022, "deno": 2018, "snowflake": 2014, "databricks": 2013, "airflow": 2015,
    "kafka": 2011, "apache spark": 2014, "pyspark": 2014, "elasticsearch": 2010, "mongodb": 2009,
    "node.js": 2009, "nodejs": 2009, ".net core": 2016, "asp.net core": 2016, "azure": 2010, "aws": 2006,
    "gcp": 2008, "google cloud": 2008, "firebase": 2012, "android": 2008, "laravel": 2011, "django": 2005,
    "flask": 2010, "spring boot": 2014, "vite": 2020, "webpack": 2012, "redux": 2015, "jetpack compose": 2021,
    "github actions": 2019,
}
_TECH_RE = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(k) for k in sorted(_TECH_SINCE, key=len, reverse=True))
                      + r")(?![a-z0-9])")
_SKILLY_RE = re.compile(r"(?<![a-z0-9])(?:python|java|javascript|sql|php|c\+\+|c#|\.net|excel|autocad|sap|oracle"
                        r"|linux|html|css|ruby|perl|matlab|" + "|".join(re.escape(k) for k in _TECH_SINCE)
                        + r")(?![a-z0-9])")


# ----------------------------------------------------------------------------------------------------------------
# Implausible achievements ("increased revenue by 900%", "single-handedly managed 250 people")
# ----------------------------------------------------------------------------------------------------------------
_PCT_RE = re.compile(_fp(r"(?<![\d.,])(\d{1,3}(?:,\d{3})*|\d+)(?:\.\d+)?\s*(?:%|٪|percent|بالمئة|بالمائة|في\s+المئة)"))
_GROW_RE = re.compile(_fp(
    r"(?<![a-z])(?:increas\w*|grew|grow\w*|boost\w*|rais\w*|doubl\w*|tripl\w*|improv\w*|expand\w*)(?![a-z])"
    r"|زياد|رفع|نمو|ارتفاع|تحسين|زیاد|بەرزکردنەوە|باشترکردن|گەشە"
))
_CUT_RE = re.compile(_fp(
    r"(?<![a-z])(?:reduc\w*|cut|cutting|decreas\w*|lower\w*|sav\w*)(?![a-z])"
    r"|خفض|تخفيض|تقليل|خفّض|کەمکردنەوە|کەمکرد|کەم\s+کرد"
))
_ALONE_RE = re.compile(_fp(
    r"(?<![a-z])(?:single[\s\-]?handed(?:ly)?|on\s+my\s+own|by\s+myself|all\s+alone)(?![a-z])"
    r"|بمفردي|بمفرده|بشكل\s+منفرد|بشكل\s+فردي|لوحدي|وحدي|بە\s*تەنها|بە\s*تەنیا|بە\s+تەنێ"
))
_BIGNUM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(?![\d.,]*\d)")
_PROJECTS_FAST_RE = re.compile(_fp(
    r"(?<![\d.,])(?P<n>\d{2,4})\s+(?:\w+\s+){0,2}?(?:projects|مشروع\w*|مشاريع|پرۆژە\w*|پڕۆژە\w*)"
    r".{0,40}?(?:(?:within|in)\s+(?:a\s+few|few|two|three|four|several|\d)\s+(?:months|weeks|days)"
    r"|خلال\s+(?:بضعة|بضع|عدة|ثلاثة|شهرين|أشهر|أسابيع)|لە\s+ماوەی\s+(?:چەند|دوو|سێ)\s+(?:مانگ|هەفتە))"
))


def _int(s: str) -> int:
    try:
        return int(s.replace(",", ""))
    except ValueError:
        return 0


def _achievement(norm: str) -> str | None:
    """Kind of implausible achievement claimed in a normalised line, or None."""
    pcts = [_int(m.group(1)) for m in _PCT_RE.finditer(norm)]
    if pcts:
        if max(pcts) >= 500 and _GROW_RE.search(norm):
            return "percent"
        if max(pcts) >= 90 and _CUT_RE.search(norm) and max(pcts) <= 100:
            return "percent"
    if _ALONE_RE.search(norm):
        nums = [_int(m.group(1)) for m in _BIGNUM_RE.finditer(_PCT_RE.sub(" ", norm))]
        if any(n >= 50 and not 1950 <= n <= 2100 for n in nums):
            return "alone"
    m = _PROJECTS_FAST_RE.search(norm)
    if m and _int(m.group("n")) >= 20:
        return "projects"
    return None


def _num(s: str) -> float | None:
    if s is None:
        return None
    s = s.strip()
    if s in _WORDNUM:
        return float(_WORDNUM[s])
    if s in _AR_WORDNUM:
        return float(_AR_WORDNUM[s])
    try:
        return float(s)
    except ValueError:
        return None


def _claims(lines: list[Line]):
    """General experience claims [(years, line)] and technology claims [(years, tech, line)]."""
    general: list[tuple[float, Line]] = []
    tech: list[tuple[float, str, Line]] = []
    for ln in lines:
        if ln.blank or ln.protected or not _CLAIM_PREFILTER_RE.search(ln.norm):
            continue
        norm = ln.norm
        for rx in _CLAIM_EN:
            for m in rx.finditer(norm):
                n = _num(m.group("n"))
                if n is None or not 0 < n <= 60:
                    continue
                mid = m.groupdict().get("mid") or ""
                post = m.groupdict().get("post") or ""
                t_mid = _TECH_RE.search(mid)
                t_post = _TECH_RE.search(post)
                if t_mid or t_post:
                    tech.append((n, (t_mid or t_post).group(1), ln))
                if not t_mid and not _SKILLY_RE.search(mid):
                    general.append((n, ln))
        for rx in _CLAIM_AR:
            for m in rx.finditer(norm):
                raw = m.group("n")
                n = _num(raw)
                if n is None or not 0 < n <= 60:
                    continue
                if "u" in rx.groupindex and m.group("u") is None and raw not in _AR_DUAL:
                    continue
                general.append((n, ln))
        for rx in _CLAIM_CKB:
            for m in rx.finditer(norm):
                n = _num(m.group("n"))
                if n is not None and 0 < n <= 60:
                    general.append((n, ln))
    return general, tech


# ----------------------------------------------------------------------------------------------------------------
# Titles
# ----------------------------------------------------------------------------------------------------------------
_TIER2_RE = re.compile(_fp(
    r"(?<![a-z])(?:head|director|chief|vp|vice\s+president|cto|ceo|cfo|coo|cio|cxo|general\s+manager"
    r"|managing\s+director|executive\s+director)(?![a-z])"
    r"|(?<!\w)(?:ال)?رئيس(?!\w)(?!\s+(?:ال)?فريق)|(?<!\w)(?:ال)?مدير\s+(?:ال)?عام|(?<!\w)(?:ال)?مدير\s+(?:ال)?تنفيذي"
    r"|(?<!\w)(?:ال)?مدير\s+(?:ال)?إدارة|نائب\s+(?:ال)?رئيس"
    r"|(?<!\w)سەرۆک(?:ی)?(?!\w)(?!\s+(?:تیم|تیپ|گروپ))|بەڕێوەبەری\s+گشتی|جێگری\s+سەرۆک"
))
_TIER1_RE = re.compile(_fp(
    r"(?<![a-z])(?:senior|sr\.?|lead|principal|manager|supervisor|team\s+leader)(?![a-z])"
    r"|(?<!\w)(?:أول|كبير)(?!\w)|(?<!\w)(?:ال)?مدير(?!\w)|(?<!\w)(?:ال)?مشرف(?:ة)?(?!\w)|قائد\s+(?:ال)?فريق|رئيس\s+(?:ال)?فريق"
    r"|(?<!\w)باڵا(?:ی)?(?!\w)|(?<!\w)بەڕێوەبەر(?:ی)?(?!\w)|(?<!\w)سەرپەرشتیار(?:ی)?(?!\w)|سەرۆکی\s+(?:تیم|تیپ|گروپ)|ڕابەری\s+تیم"
))
_JUNIOR_RE = re.compile(_fp(
    r"(?<![a-z])(?:junior|jr\.?|intern|internship|trainee|assistant|associate|apprentice|entry[\s\-]level|aspiring"
    r"|student|seeking|looking\s+for)(?![a-z])|متدرب|مساعد|مبتدئ|یاریدەدەر|قوتابی"
))


# executive / head-of-unit titles (tier 3): director, chief ... officer, VP, general manager, head of <unit>
_EXEC_RE = re.compile(_fp(
    r"(?<![a-z])(?:(?:director|chief\s+(?:[a-z&]+\s+){0,3}officer|vp|vice\s+president|cto|ceo|cfo|coo|cio|cmo|cxo"
    r"|general\s+manager|managing\s+director|executive\s+director)(?![a-z])"
    r"|head\s+of\s+(?!(?:the\s+)?department(?![a-z])))"
    r"|(?<!\w)(?:ال)?مدير\s+(?:ال)?عام|(?<!\w)(?:ال)?مدير\s+(?:ال)?تنفيذي|(?<!\w)(?:ال)?مدير\s+(?:ال)?إدارة"
    r"|نائب\s+(?:ال)?رئيس|(?<!\w)رئيس\s+قسم(?!\w)|(?<!\w)رئيس\s+مجلس"
    r"|بەڕێوەبەری\s+گشتی|جێگری\s+سەرۆک|سەرۆکی\s+بەشی\s+\S"
))


def _tier(text_norm: str) -> int:
    """0 = none, 1 = senior / lead / manager, 2 = head / chief, 3 = executive or head of a unit."""
    if not text_norm or _JUNIOR_RE.search(text_norm):
        return 0
    if _EXEC_RE.search(text_norm):
        return 3
    if _TIER2_RE.search(text_norm):
        return 2
    if _TIER1_RE.search(text_norm):
        return 1
    return 0


# ----------------------------------------------------------------------------------------------------------------
# Skills
# ----------------------------------------------------------------------------------------------------------------
_ITEM_SPLIT_RE = re.compile(r"[,،;|•·▪●◦\t]|\s{2,}|\s[-–—]\s")
_ITEM_TAIL_PAREN_RE = re.compile(r"\s*[(\[][^)\]]*[)\]]?\s*$")
_ITEM_STRIP = " .;:-–—•·*▪●◦‏‎"
_NOT_SKILL_RE = re.compile(_fp(
    r"^(?:communication|communication\s+skills|teamwork|team\s+work|team\s+player|leadership|problem[\s\-]solving"
    r"|time\s+management|critical\s+thinking|creativity|adaptability|flexibility|attention\s+to\s+detail"
    r"|work(?:ing)?\s+under\s+pressure|hard[\s\-]?working|self[\s\-]motivated|motivated|organi[sz]ed"
    r"|organi[sz]ational(?:\s+skills)?|interpersonal(?:\s+skills)?|presentation(?:\s+skills)?|negotiation"
    r"|decision[\s\-]making|multi[\s\-]?tasking|punctual(?:ity)?|reliable|fast\s+learner|quick\s+learner"
    r"|customer\s+service|emotional\s+intelligence|conflict\s+resolution|collaboration|honesty|responsibility"
    r"|analytical\s+thinking|analytical\s+skills|planning|self[\s\-]learning|research|writing|reporting"
    r"|ms\s+office|microsoft\s+office|office|word|excel|powerpoint|outlook|internet|email|typing"
    r"|microsoft\s+(?:word|excel|powerpoint|outlook)|ms\s+(?:word|excel|powerpoint|outlook)"
    r"|english|arabic|kurdish|turkish|persian|farsi|french|german|sorani|kurmanji"
    r"|advanced|intermediate|basic|beginner|fluent|native|excellent|good|very\s+good|proficient|expert"
    r"|التواصل|مهارات\s+التواصل|العمل\s+الجماعي|العمل\s+ضمن\s+فريق|القيادة|حل\s+المشكلات|إدارة\s+الوقت"
    r"|التفكير\s+النقدي|الإبداع|العمل\s+تحت\s+الضغط|الالتزام|الدقة|سرعة\s+التعلم|التنظيم|مهارات\s+العرض|التفاوض"
    r"|اتخاذ\s+القرار|العربية|الإنجليزية|الانجليزية|الكردية|التركية|الفارسية|ممتاز|جيد|جيد\s+جدا|متوسط|مبتدئ"
    r"|اللغة\s+الأم|مايكروسوفت\s+أوفيس|الحاسوب"
    r"|پەیوەندیکردن|کاری\s+بەکۆمەڵ|کاری\s+تیمی|سەرکردایەتی|چارەسەرکردنی\s+کێشە|بەڕێوەبردنی\s+کات"
    r"|بیرکردنەوەی\s+ڕەخنەگرانە|داهێنان|کارکردن\s+لەژێر\s+فشار|خێرا\s+فێربوون|ڕێکخستن|ئینگلیزی|عەرەبی|کوردی"
    r"|تورکی|فارسی|زۆر\s+باش|باش|مامناوەند|زمانی\s+دایک)$"
))
_ALIAS_GROUPS = [
    {"javascript", "js"}, {"typescript", "ts"}, {"postgresql", "postgres", "psql"}, {"kubernetes", "k8s"},
    {"react", "reactjs", "react.js"}, {"node", "nodejs", "node.js"}, {"vue", "vuejs", "vue.js"},
    {"angular", "angularjs"}, {"c#", "csharp"}, {".net", "dotnet", "asp.net"}, {"golang", "go"},
    {"power bi", "powerbi"}, {"machine learning", "ml"}, {"artificial intelligence", "ai"},
    {"amazon web services", "aws"}, {"google cloud", "gcp"}, {"microsoft azure", "azure"},
    {"ci/cd", "ci", "cd", "continuous integration"}, {"rest", "restful", "rest api", "rest apis"},
    {"mongodb", "mongo"}, {"git", "github", "gitlab", "bitbucket"}, {"tensorflow", "tf"}, {"scikit-learn", "sklearn", "scikit"},
    {"photoshop", "adobe photoshop"}, {"illustrator", "adobe illustrator"}, {"autocad", "auto cad"},
]
_ALIAS_INDEX: dict[str, set[str]] = {}
for _g in _ALIAS_GROUPS:
    for _a in _g:
        _ALIAS_INDEX.setdefault(_a, set()).update(_g)


def _skill_variants(item_f: str) -> set[str]:
    v = {item_f}
    compact = re.sub(r"[\s.\-]+", "", item_f)
    v.add(compact)
    if compact.endswith("js") and len(compact) > 4:
        v.add(compact[:-2])
    for prefix in ("ms ", "microsoft ", "adobe ", "apache ", "google "):
        if item_f.startswith(prefix) and len(item_f) > len(prefix) + 1:
            v.add(item_f[len(prefix):])
    if "/" in item_f:
        v.update(p.strip() for p in item_f.split("/") if len(p.strip()) >= 2)
    for a in list(v):
        v.update(_ALIAS_INDEX.get(a, ()))
    return {x for x in v if x}


def _contains_word(hay: str, needle: str) -> bool:
    start = 0
    n = len(needle)
    while True:
        i = hay.find(needle, start)
        if i < 0:
            return False
        before = hay[i - 1] if i > 0 else " "
        after = hay[i + n] if i + n < len(hay) else " "
        if not (before.isalnum() or before in "+#") and not (after.isalnum() or after in "+#"):
            return True
        start = i + 1


def _skill_items(lines: list[Line]) -> list[tuple[str, Line]]:
    items: list[tuple[str, Line]] = []
    for ln in lines:
        if ln.section != "skills" or ln.blank or ln.protected or (ln.heading and not ln.inline):
            continue
        text = ln.text
        if ln.inline and ":" in text:
            text = text[text.find(":") + 1:]
        if ":" in text:
            left, right = text.split(":", 1)
            if len(left.split()) <= 4 and right.strip():
                text = right
        for part in _ITEM_SPLIT_RE.split(text):
            p = part.strip(_ITEM_STRIP)
            p = _ITEM_TAIL_PAREN_RE.sub("", p).strip(_ITEM_STRIP)
            if len(p) < 2 or len(p) > 40 or len(p.split()) > 4 or not any(ch.isalpha() for ch in p):
                continue
            if _NOT_SKILL_RE.match(fold(p)):
                continue
            items.append((p, ln))
    return items


# ----------------------------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------------------------
def _union_months(spans: list[Span], cap: int) -> int:
    ivs = sorted((s.s_exp, min(s.e_exp, cap)) for s in spans if min(s.e_exp, cap) > s.s_exp)
    total = 0
    cur_s = cur_e = None
    for a, b in ivs:
        if cur_e is None or a > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = a, b
        else:
            cur_e = max(cur_e, b)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def _rng(sp: Span) -> list:
    return [sp.start_txt, sp.end_txt]


def _degree_name(sp: Span, lines: list[Line]) -> str:
    t = sp.title or sp.remainder_text or sp.line
    return t[:90]


def _edu_cover(sp: Span) -> tuple[int, int]:
    """Study interval of an education span (single graduation dates get a typical duration)."""
    if not sp.single:
        return sp.s_exp, sp.e_exp
    years = {"phd": 3, "bachelor": 4, "master": 2, "diploma": 2}.get(sp.level, 2)
    return sp.e_exp - years * 12, sp.e_exp


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


# ----------------------------------------------------------------------------------------------------------------
# main entry point
# ----------------------------------------------------------------------------------------------------------------
_LATIN_RE = re.compile(r"[A-Za-z]")
_ARABIC_RE = re.compile(r"[ء-يٱ-ۓە]")
# two sentences / bullets glued together without a space ("...year-end closing.Prepared invoices")
_RUN_TOGETHER_RE = re.compile(r"(?<![A-Za-z.])[a-z]{2,}[a-z]\.[A-Z][a-z]{2,}(?![A-Za-z]*\.(?:com|net|org|io)\b)"
                              r"|[ء-يٱ-ە]{2}\.[ء-يٱ-ە]{2}")
_URLISH_RE = re.compile(r"https?://|www\.|@", re.I)
_HAS_NUM_RE = re.compile(r"\d")
# how common each date style is (tie-break when two roles use two different styles once each)
_STYLE_PRIOR = {"mon_short": 4, "month_name": 4, "mon_long": 2, "month_eg": 2, "mm/yyyy": 2, "dd/mm/yyyy": 1,
                "yyyy/mm": 1}
# names of languages (to accept a language list without its own heading, e.g. inside the skills section)
_LANG_NAME_RE = re.compile(_fp(
    r"(?<![a-z])(english|arabic|kurdish|turkish|persian|farsi|french|german|spanish|russian|syriac|assyrian)(?![a-z])"
    r"|(?<!\w)(?:ال)?(إنجليزية|انجليزية|إنكليزية|انكليزية|عربية|كردية|تركية|فارسية|فرنسية|ألمانية)(?!\w)"
    r"|(?<!\w)(ئینگلیزی|عەرەبی|کوردی|تورکی|فارسی|فەڕەنسی|ئەڵمانی)(?!\w)"
))
_BULLET_CHARS = " -*•·▪●◦‣►▶✓✔➢➤→○■□◆◇–"


def run_checks(cv_text: str, job: dict | None = None, today: date | None = None,
               visual_order: bool = False) -> CheckerReport:
    """Run every rule on a CV. `job` is accepted for API symmetry (rules are job-independent).
    visual_order=True for OCR output (see dates.extract_spans): reversed year ranges on right-to-left lines are
    treated as a bidi artefact, not as impossible dates."""
    today = today or date.today()
    text = cv_text or ""
    today_idx = month_index(today)
    lines = prepare_lines(text)
    spans = extract_spans(lines, today, visual_order=visual_order)
    work = [s for s in spans if s.kind == "work"]
    edu = [s for s in spans if s.kind == "education"]
    report = CheckerReport(
        work_ranges=[span_to_range(s) for s in work],
        education_ranges=[span_to_range(s) for s in edu],
        word_count=len(text.split()),
    )
    findings: list[Finding] = []

    def add(code: str, severity: str, params: dict, evidence: str = "", location: str = "") -> None:
        findings.append(Finding(code, severity, params, evidence.strip(), location))

    # ---------------- work timeline ----------------
    valid_work = []
    for s in work:
        if s.reversed:
            add("unrealistic_claim", "medium", {"variant": "dates_reversed", "start": s.start_txt, "end": s.end_txt,
                                                "title": s.title, "line": s.line_idx + 1}, s.line, "experience")
        elif s.future_start:
            add("unrealistic_claim", "medium", {"variant": "future_start", "start": s.start_txt, "end": s.end_txt,
                                                "title": s.title, "line": s.line_idx + 1}, s.line, "experience")
        else:
            valid_work.append(s)
    computed_months = _union_months(valid_work, today_idx + 1)
    report.computed_years = round(computed_months / 12.0, 1)

    # overlaps (definite overlap > 1 month)
    ordered = sorted(valid_work, key=lambda s: (s.s_exp, s.e_exp))
    n_overlaps = 0
    for i in range(len(ordered)):
        a = ordered[i]
        for j in range(i + 1, len(ordered)):
            b = ordered[j]
            if a.line == b.line and a.s_exp == b.s_exp and a.e_exp == b.e_exp:
                continue                                    # duplicated line (OCR / repeated header)
            definite = min(a.e_lo, b.e_lo) - max(a.s_hi, b.s_hi)
            if definite < OVERLAP_MIN_MONTHS:
                continue
            expected = max(definite, min(a.e_exp, b.e_exp) - max(a.s_exp, b.s_exp))
            part = a.part_time or b.part_time
            sev = "low" if part or expected <= 3 else ("medium" if expected < 12 else "high")
            add("date_overlap", sev, {"a": _rng(a), "b": _rng(b), "months": int(expected), "part_time": part,
                                      "title_a": a.title, "title_b": b.title, "line": b.line_idx + 1},
                b.line, "experience")
            n_overlaps += 1
            if n_overlaps >= 3:
                break
        if n_overlaps >= 3:
            break

    # gaps between consecutive (merged) work periods, never up to today
    if len(ordered) >= 2:
        edu_cover = [_edu_cover(s) for s in edu if not s.reversed]
        blk_hi = ordered[0].e_hi
        blk_exp = ordered[0].e_exp
        blk_span = ordered[0]
        n_gaps = 0
        for s in ordered[1:]:
            definite = s.s_lo - blk_hi
            if definite >= GAP_MIN_MONTHS and n_gaps < 3:
                gap_iv = (blk_exp, s.s_exp)
                gap_len = max(1, gap_iv[1] - gap_iv[0])
                covered = max((_overlap(gap_iv, c) for c in edu_cover), default=0)
                if covered * 2 < gap_len:
                    months = max(definite, gap_len)
                    sev = "low" if months <= 12 else ("medium" if months <= 24 else "high")
                    add("timeline_gap", sev, {"a": blk_span.end_txt, "b": s.start_txt, "months": int(months),
                                              "title_a": blk_span.title, "title_b": s.title,
                                              "line": s.line_idx + 1}, s.line, "experience")
                    n_gaps += 1
            if s.e_hi > blk_hi:
                blk_hi = s.e_hi
            if s.e_exp > blk_exp:
                blk_exp, blk_span = s.e_exp, s

    # ---------------- formatting: date style changes between roles ----------------
    styled = [s for s in work if s.fmt and s.fmt not in ("yyyy", "mon_any") and not s.single and s.date_text]
    style_counts: dict[str, int] = {}
    for s in styled:
        style_counts[s.fmt] = style_counts.get(s.fmt, 0) + 1
    if len(style_counts) >= 2:
        major = max(style_counts, key=lambda k: (style_counts[k], _STYLE_PRIOR.get(k, 0),
                                                 -[x.fmt for x in styled].index(k)))
        odd = next(s for s in styled if s.fmt != major)
        add("formatting", "low", {"variant": "date_style", "value": odd.date_text, "line": odd.line_idx + 1},
            odd.date_text, "experience")

    # ---------------- claimed experience ----------------
    general, tech = _claims(lines)
    if general:
        claimed, claim_line = max(general, key=lambda t: t[0])
        report.claimed_years = claimed
        computed = report.computed_years
        if valid_work:
            diff = claimed - computed
            if diff > max(1.5, 0.25 * computed):
                sev = "high" if diff >= 5 or (computed > 0 and claimed >= 2 * computed) else (
                    "medium" if diff >= 3 else "low")
                add("experience_mismatch", sev, {"claimed": _fmt_years(claimed), "computed": _fmt_years(computed),
                                                 "line": claim_line.idx + 1}, claim_line.text, claim_line.section)
    for n, name, ln in tech:
        since = _TECH_SINCE.get(name)
        if since and n > (today.year - since) + 1:
            add("unrealistic_claim", "medium", {"variant": "tech_years", "tech": name, "claimed": _fmt_years(n),
                                                "max_years": today.year - since, "line": ln.idx + 1},
                ln.text, ln.section)
            break

    # ---------------- implausible achievements ----------------
    n_ach = 0
    for ln in lines:
        if ln.blank or ln.protected or ln.contact or ln.heading and not ln.inline:
            continue
        if ln.section in ("skills", "languages", "contact", "personal", "references") or not _HAS_NUM_RE.search(ln.norm):
            continue
        kind = _achievement(ln.norm)
        if kind:
            quote = ln.text.lstrip(_BULLET_CHARS).strip() or ln.text
            add("unrealistic_claim", "medium", {"variant": "achievement", "kind": kind, "claim": quote[:160],
                                                "line": ln.idx + 1}, quote, ln.section)
            n_ach += 1
            if n_ach >= 2:
                break

    # ---------------- seniority vs career length ----------------
    seniority_lines: set[int] = set()
    if valid_work:
        years = report.computed_years
        cands: list[tuple[int, Line, str]] = []          # (tier, line, title text)
        for s in valid_work:
            t = _tier(s.remainder_norm)
            if t:
                cands.append((t, lines[s.line_idx], s.remainder_text or s.title))
            for k in s.ctx:
                t = _tier(lines[k].norm)
                if t:
                    cands.append((t, lines[k], lines[k].text))
        nonblank = 0
        for ln in lines:
            if ln.blank:
                continue
            nonblank += 1
            if ln.section != "header" or nonblank > 8:
                break
            if nonblank == 1 or ln.protected or ln.contact or ln.words > 8:   # first line = the person's name
                continue
            t = _tier(ln.norm)
            if t:
                cands.append((t, ln, ln.text))
        if cands:
            tier, ln, title = max(cands, key=lambda c: c[0])
            if tier == 3 and years < EXEC_MAX_YEARS:
                # executive / head-of-unit title on a short career: inflated title
                sev = "medium" if years < 4.5 else "low"
                add("inflated_title", sev, {"variant": "exec", "title": title[:80], "years": _fmt_years(years),
                                            "required": _fmt_years(DIRECTOR_MIN_YEARS), "line": ln.idx + 1},
                    ln.text, ln.section)
                seniority_lines.add(ln.idx)
            elif tier in (1, 2):
                need = DIRECTOR_MIN_YEARS if tier == 2 else SENIOR_MIN_YEARS
                if years < need:
                    sev = "medium" if years < need * 0.6 else "low"
                    add("seniority_mismatch", sev, {"title": title[:80], "years": _fmt_years(years),
                                                    "required": _fmt_years(need), "line": ln.idx + 1},
                        ln.text, ln.section)
                    seniority_lines.add(ln.idx)

    # inflated title: junior role followed by a director/head role within ~2 years
    for prev, nxt in zip(ordered, ordered[1:]):
        if any(f.code == "inflated_title" for f in findings):
            break
        prev_ctx = " ".join([prev.remainder_norm] + [lines[k].norm for k in prev.ctx])
        nxt_lines = [(nxt.remainder_norm, lines[nxt.line_idx], nxt.remainder_text)] + \
                    [(lines[k].norm, lines[k], lines[k].text) for k in nxt.ctx]
        if not _JUNIOR_RE.search(prev_ctx):
            continue
        for norm, ln, txt in nxt_lines:
            if _tier(norm) >= 2 and ln.idx not in seniority_lines and nxt.s_exp - prev.s_exp <= 24:
                add("inflated_title", "medium", {"title": txt[:80], "from_title": prev.title[:80],
                                                 "years": _fmt_years((nxt.s_exp - prev.s_exp) / 12.0),
                                                 "line": ln.idx + 1}, ln.text, "experience")
                break

    # ---------------- education ----------------
    for s in edu:
        name = _degree_name(s, lines)
        if s.reversed:
            add("degree_dates_impossible", "high", {"variant": "end_before_start", "degree": name,
                                                    "start": s.start_txt, "end": s.end_txt, "line": s.line_idx + 1},
                s.line, "education")
        elif not s.ongoing and not s.expected and s.e_lo > today_idx + 1:
            add("degree_dates_impossible", "medium", {"variant": "future", "degree": name, "end": s.end_txt,
                                                      "line": s.line_idx + 1}, s.line, "education")
    order = {"bachelor": 1, "master": 2, "phd": 3}
    flagged_order = False
    for hi in edu:
        if flagged_order or hi.reversed or order.get(hi.level, 0) < 2:
            continue
        for lo in edu:
            if lo is hi or lo.reversed or not (0 < order.get(lo.level, 0) < order[hi.level]):
                continue
            if not hi.single and not lo.single:
                bad = hi.e_hi <= lo.s_lo
            else:
                bad = hi.e_hi <= lo.e_lo - 1 and hi.e_exp < lo.e_exp
            if bad:
                add("degree_dates_impossible", "high", {
                    "variant": "order", "degree": _degree_name(hi, lines), "end": hi.end_txt,
                    "other_degree": _degree_name(lo, lines), "other_start": lo.start_txt if not lo.single else lo.end_txt,
                    "line": hi.line_idx + 1}, hi.line, "education")
                flagged_order = True
                break

    # ---------------- contact information ----------------
    emails, bad_emails, phones, bad_phones = _contacts(lines)
    report.emails = [e for e, _ in emails]
    report.phones = [p for p, _, _ in phones]
    for val, ln in bad_emails[:2]:
        add("email_invalid", "medium", {"value": val, "line": ln.idx + 1}, val, ln.section)
    for val, ln in bad_phones[:2]:
        add("phone_invalid", "medium", {"value": val, "line": ln.idx + 1}, val, ln.section)
    no_email = not emails and not bad_emails
    no_phone = not phones and not bad_phones
    if no_email and no_phone:
        add("missing_contact", "medium", {"field": "email_phone"})
    elif no_email:
        add("missing_contact", "medium", {"field": "email"})
    elif no_phone:
        add("missing_contact", "medium", {"field": "phone"})
    if len(emails) >= 2 and len({ln.idx for _, ln in emails}) >= 2:
        (v1, _l1), (v2, l2) = emails[0], next(e for e in emails[1:] if e[1].idx != emails[0][1].idx)
        add("contact_inconsistent", "low", {"field": "email", "values": [v1, v2], "line": l2.idx + 1},
            l2.text if len(l2.text) <= 160 else v2, l2.section)
    if len(phones) >= 2 and len({ln.idx for _, _, ln in phones}) >= 2:
        p1 = phones[0]
        p2 = next(p for p in phones[1:] if p[2].idx != p1[2].idx)
        add("contact_inconsistent", "low", {"field": "phone", "values": [p1[0], p2[0]], "line": p2[2].idx + 1},
            p2[2].text if len(p2[2].text) <= 160 else p2[0], p2[2].section)

    # ---------------- sections ----------------
    heads = {ln.heading for ln in lines if ln.heading}
    sections = {
        "experience": "experience" in heads or bool(work),
        "education": "education" in heads or bool(edu),
        "skills": "skills" in heads,
        "languages": "languages" in heads or any(
            len(set(_LANG_NAME_RE.findall(ln.norm))) >= 2 for ln in lines if not ln.blank and not ln.protected),
        "projects": "projects" in heads,
        "summary": "summary" in heads,
        "certifications": "certifications" in heads,
        "contact": "contact" in heads or bool(emails or phones or bad_emails or bad_phones),
    }
    report.sections = sections
    for key, sev in (("experience", "medium"), ("education", "medium"), ("skills", "low"), ("languages", "low")):
        if not sections[key]:
            add("missing_section", sev, {"section": key})

    # ---------------- skills without evidence ----------------
    if sections["skills"]:
        evidence_lines = [ln for ln in lines if ln.section in ("experience", "projects") and not ln.blank
                          and not (ln.heading and not ln.inline)]
        ev_text = "\n".join(ln.norm for ln in evidence_lines)
        if len(ev_text.split()) >= 25:
            items = _skill_items(lines)
            seen: set[str] = set()
            uniq = []
            for item, ln in items:
                f = fold(item).strip()
                if f not in seen:
                    seen.add(f)
                    uniq.append((item, f, ln))
            if len(uniq) >= 3:
                missing = [(item, ln) for item, f, ln in uniq
                           if not any(_contains_word(ev_text, v) for v in _skill_variants(f))]
                if missing and (len(uniq) - len(missing)) / len(uniq) >= 0.5:
                    for item, ln in missing[:3]:
                        add("skill_without_evidence", "low", {"skill": item, "line": ln.idx + 1}, item, "skills")

    # ---------------- spelling / grammar ----------------
    items = []
    nonblank = 0
    for ln in lines:
        if ln.blank:
            continue
        nonblank += 1
        if ln.protected or ln.contact or ln.section in ("contact", "personal"):
            continue
        if ln.section == "header" and nonblank <= 4:
            continue
        mode = "map_only" if ln.section in ("skills", "languages", "references", "certifications") else "full"
        items.append((ln.idx, ln.text, ln.section, mode))
    for idx, text_line, sec, mode in items:
        if mode == "full" and _RUN_TOGETHER_RE.search(text_line) and not _URLISH_RE.search(text_line):
            add("formatting", "low", {"variant": "run_together", "line": idx + 1},
                text_line.lstrip("".join(_BULLET_CHARS)).strip(), sec)
            break
    findings.extend(check_spelling(items, limit=5))
    findings.extend(check_grammar([it for it in items if it[3] == "full"], limit=3))

    # red flags first (by severity), then mistakes; stable within groups
    findings.sort(key=lambda f: (f.kind != "red_flag", -SEV_RANK.get(f.severity, 0)))
    report.findings = findings
    n_lat = len(_LATIN_RE.findall(text))
    n_ar = len(_ARABIC_RE.findall(text))
    tot = n_lat + n_ar
    report.script_ratio = {"latin": round(n_lat / tot, 3) if tot else 0.0,
                           "arabic": round(n_ar / tot, 3) if tot else 0.0}
    return report


def _fmt_years(y: float) -> float | int:
    y = round(float(y), 1)
    return int(y) if y == int(y) else y


# ----------------------------------------------------------------------------------------------------------------
# numeric summary (ranker features). Deliberately excludes anything language/script related.
# ----------------------------------------------------------------------------------------------------------------
_SUMMARY_SECTIONS = ("experience", "education", "skills", "languages", "projects", "summary", "certifications",
                     "contact")
SUMMARY_KEYS: list[str] = (
    [f"n_{code}" for code in ISSUE_CODES]
    + ["n_findings", "n_red_flags", "n_mistakes", "max_severity", "max_red_flag_severity", "severity_sum",
       "red_flag_severity_sum", "computed_years", "claimed_years", "has_claim", "claim_excess", "n_ranges",
       "n_work_ranges", "n_education_ranges", "has_email", "has_phone", "n_emails", "n_phones", "word_count"]
    + [f"section_{k}" for k in _SUMMARY_SECTIONS]
)


def summarize_report(report: CheckerReport) -> dict:
    """Numeric facts of a CheckerReport (stable keys = SUMMARY_KEYS, all int/float)."""
    counts = {code: 0 for code in ISSUE_CODES}
    for f in report.findings:
        if f.code in counts:
            counts[f.code] += 1
    sev = [SEV_RANK.get(f.severity, 0) for f in report.findings]
    rf_sev = [SEV_RANK.get(f.severity, 0) for f in report.findings if f.kind == "red_flag"]
    claimed = report.claimed_years
    out: dict = {f"n_{code}": counts[code] for code in ISSUE_CODES}
    out.update({
        "n_findings": len(report.findings),
        "n_red_flags": len(rf_sev),
        "n_mistakes": len(report.findings) - len(rf_sev),
        "max_severity": max(sev, default=0),
        "max_red_flag_severity": max(rf_sev, default=0),
        "severity_sum": sum(sev),
        "red_flag_severity_sum": sum(rf_sev),
        "computed_years": float(report.computed_years or 0.0),
        "claimed_years": float(claimed) if claimed is not None else 0.0,
        "has_claim": int(claimed is not None),
        "claim_excess": round(max(0.0, float(claimed) - float(report.computed_years or 0.0)), 1)
        if claimed is not None else 0.0,
        "n_ranges": len(report.work_ranges) + len(report.education_ranges),
        "n_work_ranges": len(report.work_ranges),
        "n_education_ranges": len(report.education_ranges),
        "has_email": int(bool(report.emails)),
        "has_phone": int(bool(report.phones)),
        "n_emails": len(report.emails),
        "n_phones": len(report.phones),
        "word_count": int(report.word_count or 0),
    })
    for k in _SUMMARY_SECTIONS:
        out[f"section_{k}"] = int(bool(report.sections.get(k)))
    return out
