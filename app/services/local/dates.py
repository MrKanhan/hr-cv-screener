"""Date-range extraction for CVs written in English, Arabic or Central Kurdish (Sorani).

Everything works line by line: each original line is kept verbatim (it becomes the evidence quote of a finding)
and a *normalised* copy is used for matching. Normalisation folds Arabic-Indic / Persian digits to ASCII, strips
bidi marks, tatweel and harakat, unifies letter variants (ي/ى→ی, ك→ک, أ/إ/آ→ا, ة/ە→ه, ڕ→ر, ڵ→ل, ۆ→و, ێ→ی) and dash
variants, and lower-cases Latin text. All patterns below are written in natural spelling and folded the same way
at import time, so they match regardless of which keyboard/OCR variant produced the text.

Internally every date boundary is an integer month index (year * 12 + month - 1) with an uncertainty interval:
a year-only boundary ("2018") could be any month of that year. Checks use the *definite* bounds so that year-only
CVs ("2015 - 2018", "2018 - 2021") never produce fake overlaps or gaps.
"""
from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from .types import DateRange

__all__ = [
    "normalize_digits", "fold", "fold_pattern", "Line", "Span", "prepare_lines", "extract_spans",
    "parse_date_ranges", "span_to_range", "month_index", "SECTION_KEYS",
]

# ----------------------------------------------------------------------------------------------------------------
# Character normalisation
# ----------------------------------------------------------------------------------------------------------------
_DIGIT_TABLE = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGIT_TABLE.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})


def normalize_digits(text: str) -> str:
    """Arabic-Indic ٠-٩ and Persian/Kurdish ۰-۹ digits -> ASCII 0-9 (everything else unchanged)."""
    if not text:
        return ""
    return text.translate(_DIGIT_TABLE)


_DELETABLE = set("\u0640\u00ad\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
                 "\u2066\u2067\u2068\u2069\u061c\ufeff\u0670")
_DELETABLE.update(chr(c) for c in range(0x064B, 0x0660))    # harakat, shadda, sukun, combining hamza
_DELETABLE.update(chr(c) for c in range(0x06D6, 0x06EE))    # Quranic annotation marks
_SLOW_RE = re.compile("[" + "".join(re.escape(c) for c in sorted(_DELETABLE)) + "\ufb50-\ufdff\ufe70-\ufefe]")

_FOLD: dict[int, str] = dict(_DIGIT_TABLE)


def _fold_map(chars: str, target: str) -> None:
    for c in chars:
        _FOLD[ord(c)] = target


_fold_map("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043\ufe58\ufe63\uff0d", "-")
_fold_map("\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000\t", " ")
_fold_map("\u060c\u066c", ",")
_fold_map("\u061b", ";")
_fold_map("\u061f", "?")
_fold_map("\u066b", ".")
_fold_map("\u066a", "%")
_fold_map("\uff1a", ":")
_fold_map("أإآٱ", "ا")
_fold_map("يى", "ی")
_fold_map("ك", "ک")
_fold_map("ةەھۀ", "ه")
_fold_map("ڕ", "ر")
_fold_map("ڵ", "ل")
_fold_map("ۆؤ", "و")
_fold_map("ێ", "ی")


def _is_presentation(ch: str) -> bool:
    return "\ufb50" <= ch <= "\ufdff" or "\ufe70" <= ch <= "\ufefe"


def _strip_slow(text: str) -> str:
    out = []
    for ch in text:
        if ch in _DELETABLE:
            continue
        out.append(unicodedata.normalize("NFKC", ch) if _is_presentation(ch) else ch)
    return "".join(out)


def fold(text: str) -> str:
    """Matching key of a text: digits/letters/dashes folded, marks removed, Latin lower-cased."""
    if not text:
        return ""
    if _SLOW_RE.search(text):
        text = _strip_slow(text)
    return text.translate(_FOLD).lower()


def _fp(pattern: str) -> str:
    """Fold the literal Arabic/Kurdish letters of a regex pattern (no lower-casing: keeps \\S, \\W ... intact)."""
    return pattern.translate(_FOLD)


fold_pattern = _fp


def _norm_line(line: str) -> tuple[str, list[int] | None]:
    """Normalised copy of one line + index map (normalised position -> original position; None = identity)."""
    if not _SLOW_RE.search(line):
        n = line.translate(_FOLD).lower()
        if len(n) == len(line):
            return n, None
        return line.translate(_FOLD), None
    out: list[str] = []
    imap: list[int] = []
    for i, ch in enumerate(line):
        if ch in _DELETABLE:
            continue
        if _is_presentation(ch):
            for c in unicodedata.normalize("NFKC", ch):
                out.append(c)
                imap.append(i)
        else:
            out.append(ch)
            imap.append(i)
    s = "".join(out).translate(_FOLD)
    low = s.lower()
    return (low if len(low) == len(s) else s), imap


# ----------------------------------------------------------------------------------------------------------------
# Section headings (EN / AR / CKB)
# ----------------------------------------------------------------------------------------------------------------
SECTION_KEYS = ("header", "experience", "education", "skills", "languages", "projects", "summary", "contact",
                "certifications", "personal", "references", "other")

_HEADING_WORDS: dict[str, list[str]] = {
    "experience": [
        "experience", "experiences", "work experience", "professional experience", "work history", "employment",
        "employment history", "career history", "professional background", "relevant experience",
        "working experience", "work experiences", "job history", "practical experience", "career experience",
        "internships", "internship", "internship experience", "experience and employment",
        "الخبرات", "الخبرة", "الخبرة العملية", "الخبرات العملية", "الخبرة المهنية", "الخبرات المهنية",
        "الخبرات الوظيفية", "الخبرة الوظيفية", "الخبرات السابقة", "الخبرة السابقة", "سجل العمل",
        "التاريخ الوظيفي", "خبرات العمل", "الخبرات العملية والمهنية", "الخبرة العملية والمهنية", "الخبرة في العمل", "الخبرة العملية السابقة", "المسيرة المهنية",
        "ئەزموون", "ئەزموونی کار", "ئەزموونی کاری", "ئەزموونەکان", "ئەزموونی پیشەیی", "ئەزموونی کارکردن",
        "مێژووی کار", "مێژووی کارکردن", "ئەزموونە کارییەکان", "ئەزموونی کارەکان", "ئەزموونی پیشەگەری",
    ],
    "education": [
        "education", "educational background", "academic background", "qualifications", "academic qualifications",
        "education and training", "education & training", "academic history", "academic record",
        "education and qualifications", "education & qualifications", "educational qualifications",
        "academic education", "education history",
        "التعليم", "المؤهلات العلمية", "المؤهلات", "المؤهل العلمي", "المؤهلات الأكاديمية", "التحصيل الدراسي",
        "التحصيل العلمي", "الدراسة", "الشهادات العلمية", "الشهادات الأكاديمية", "التعليم والمؤهلات",
        "المستوى التعليمي", "المؤهلات التعليمية", "الخلفية الأكاديمية", "التعليم الأكاديمي",
        "خوێندن", "بڕوانامە", "بڕوانامەکان", "خوێندنی ئەکادیمی", "باکگراوندی ئەکادیمی", "پێشینەی خوێندن",
        "بڕوانامە ئەکادیمییەکان", "خوێندن و بڕوانامە", "خوێندن و بڕوانامەکان", "ئاستی خوێندن",
        "بڕوانامەی ئەکادیمی", "باشینەی خوێندن",
    ],
    "skills": [
        "skills", "technical skills", "core skills", "key skills", "skill set", "skillset", "competencies",
        "core competencies", "skills and abilities", "skills & abilities", "professional skills", "it skills",
        "computer skills", "tools and technologies", "tools & technologies", "technical expertise",
        "areas of expertise", "skills summary", "hard skills", "soft skills", "skills and competencies",
        "skills & competencies", "key competencies", "technical competencies", "abilities",
        "المهارات", "المهارات التقنية", "المهارات الفنية", "المهارات الشخصية", "المهارات المهنية", "مهارات",
        "المهارات الحاسوبية", "مهارات الحاسوب", "المهارات والقدرات", "المهارات التقنية والفنية", "القدرات", "المهارات والكفاءات", "الكفاءات",
        "کارامەییەکان", "کارامەیی", "لێهاتوویی", "لێهاتووییەکان", "شارەزایی", "شارەزاییەکان", "تواناکان",
        "کارامەییە تەکنیکییەکان", "توانا تەکنیکییەکان", "شارەزایی تەکنیکی", "کارامەییە کەسییەکان",
        "توانا و کارامەییەکان", "کارامەیی تەکنیکی", "کارامەییە سەرەکییەکان",
    ],
    "languages": [
        "languages", "language skills", "language proficiency", "اللغات", "المهارات اللغوية", "اللغة",
        "زمانەکان", "زمان", "شارەزایی زمان", "توانای زمان", "زمانە زانراوەکان",
    ],
    "projects": [
        "projects", "key projects", "personal projects", "selected projects", "academic projects",
        "project experience", "notable projects", "المشاريع", "المشروعات", "مشاريع", "المشاريع الشخصية", "أبرز المشاريع",
        "پرۆژەکان", "پرۆژە", "پڕۆژەکان",
    ],
    "summary": [
        "summary", "profile", "professional summary", "about me", "objective", "career objective",
        "professional profile", "personal statement", "personal profile", "career summary", "executive summary",
        "overview", "professional overview", "summary of qualifications",
        "الملخص", "ملخص", "نبذة", "نبذة عني", "الملخص المهني", "الهدف الوظيفي", "الهدف المهني", "نبذة شخصية",
        "الملف الشخصي", "نبذة مختصرة", "الملخص الشخصي", "ملخص مهني",
        "پوختە", "دەربارەی من", "ئامانج", "ئامانجی کاری", "پوختەی پیشەیی", "پرۆفایل", "کورتەیەک دەربارەی من",
        "کورتە", "ئامانجی پیشەیی",
    ],
    "contact": [
        "contact", "contact information", "contact info", "contact details", "contacts", "معلومات الاتصال",
        "بيانات الاتصال", "التواصل", "معلومات التواصل", "بيانات التواصل", "الاتصال", "پەیوەندی",
        "زانیاری پەیوەندی", "زانیاریی پەیوەندی", "پەیوەندیکردن", "زانیارییەکانی پەیوەندی",
        "زانیاری پەیوەندیکردن",
    ],
    "certifications": [
        "certifications", "certificates", "certification", "courses", "trainings", "training courses",
        "licenses", "licenses and certifications", "licenses & certifications", "courses and certifications",
        "courses & certifications", "courses and certificates", "courses & certificates",
        "professional development", "certifications and courses", "training and certifications",
        "الشهادات", "الدورات", "الدورات التدريبية", "الشهادات المهنية", "الدورات والشهادات", "الشهادات والدورات",
        "التدريب", "خولەکان", "خول", "خولە ڕاهێنانییەکان", "بڕوانامە پیشەییەکان", "ڕاهێنان",
        "خول و بڕوانامەکان", "بڕوانامە و خولەکان", "خولەکان و بڕوانامەکان", "خول و بڕوانامە پیشەییەکان",
    ],
    "personal": [
        "personal information", "personal details", "personal data", "personal info",
        "المعلومات الشخصية", "البيانات الشخصية", "معلومات شخصية",
        "زانیاریی کەسی", "زانیاری کەسی", "زانیارییە کەسییەکان",
    ],
    "references": ["references", "referees", "المراجع", "المعرفون", "سەرچاوەکان", "ناساندنەکان"],
    "other": [
        "interests", "hobbies", "awards", "achievements", "honors", "honours", "awards and achievements",
        "volunteer", "volunteering", "volunteer experience", "volunteer work", "publications", "activities",
        "extracurricular activities", "memberships", "affiliations", "hobbies and interests",
        "الهوايات", "الاهتمامات", "الجوائز", "الإنجازات", "التطوع", "العمل التطوعي", "الأنشطة", "المنشورات",
        "خولیاکان", "حەزەکان", "خەڵاتەکان", "دەستکەوتەکان", "خۆبەخشی", "کاری خۆبەخشی", "چالاکییەکان",
        "بڵاوکراوەکان",
    ],
}
# sections whose heading may carry content on the same line ("Skills: Python, SQL"); such a line does NOT change
# the section of the following lines (protects against "Tools: Git" inside a job description).
_INLINE_OK = {"skills", "languages", "education", "certifications", "summary", "projects", "contact"}

_HEADINGS: dict[str, str] = {}
for _key, _words in _HEADING_WORDS.items():
    for _w in _words:
        _f = fold(_w)
        _HEADINGS.setdefault(_f, _key)
        if _f.startswith("ال") and len(_f) > 4:           # Arabic heading without the article
            _HEADINGS.setdefault(_f[2:], _key)

_HEAD_LEAD_RE = re.compile(r"^[\s\-*•·▪●◦‣►▶✓✔➢➤#=_~>|.)(\[\]\d]*")
_HEAD_TAIL_RE = re.compile(r"[\s:\-*=_~|#.]*$")
_PAREN_RE = re.compile(r"\([^)]*\)")
_CONJ_RE = re.compile(r"\s+(?:and|&|\+)\s+|\s+و\s*")   # "skills and languages", "المهارات واللغات", "x و y"
_WS_RE = re.compile(r"\s+")


def _clean_heading(s: str) -> str:
    s = _HEAD_LEAD_RE.sub("", s)
    s = _HEAD_TAIL_RE.sub("", s)
    return _WS_RE.sub(" ", s).strip()


def _lookup_heading(s: str) -> str | None:
    c = _clean_heading(s)
    if not c or len(c) > 50:
        return None
    key = _HEADINGS.get(c)
    if key:
        return key
    if "(" in c:                                   # "الخبرة العملية (Work Experience)"
        key = _HEADINGS.get(_clean_heading(_PAREN_RE.sub(" ", c)))
        if key:
            return key
    if "/" in c or "|" in c:                       # bilingual "Experience / الخبرة"
        for part in re.split(r"[/|]", c):
            key = _HEADINGS.get(_clean_heading(part))
            if key:
                return key
    parts = [p for p in _CONJ_RE.split(c) if p.strip()]
    if len(parts) >= 2:                            # combined "المهارات واللغات" / "Skills & Languages"
        keys = [_HEADINGS.get(_clean_heading(p)) for p in parts]
        if all(keys):                              # every part must be a heading ("Languages and frameworks" is not)
            return keys[0]
    return None


def _detect_heading(norm: str) -> tuple[str, int, bool] | None:
    """(section key, offset where inline content starts, inline?) or None."""
    s = norm.strip()
    if not s or len(s) > 70:
        return None
    if len(s.split()) <= 6:
        key = _lookup_heading(s)
        if key:
            return key, len(norm), False
    colon = s.find(":")
    if 0 < colon <= 40:
        key = _lookup_heading(s[:colon])
        if key and s[colon + 1:].strip():
            if key in _INLINE_OK:
                return key, norm.find(":") + 1, True
            return None
    return None


# ----------------------------------------------------------------------------------------------------------------
# Line classification helpers
# ----------------------------------------------------------------------------------------------------------------
# Lines about protected attributes (birth date, age, marital status, nationality, ...) are ignored ENTIRELY.
_PROTECTED_ANY_RE = re.compile(_fp(
    r"date\s+of\s+birth|birth\s*date|birthday|place\s+of\s+birth|(?<![a-z])d\.?\s?o\.?\s?b\.?(?![a-z])"
    r"|(?<![a-z])born(?![a-z])|marital|nationality|citizenship|religion|ethnicity|disability|gender"
    r"|military\s+service|passport|national\s+id"
    r"|تاريخ\s+الميلاد|تاريخ\s+الولادة|مكان\s+الميلاد|محل\s+الميلاد|مكان\s+الولادة|المواليد|مواليد"
    r"|الحالة\s+الاجتماعية|الحالة\s+الزوجية|الجنسية|الديانة|المذهب|القومية|جواز\s+السفر|الخدمة\s+العسكرية"
    r"|لەدایکبوون|لە\s+دایکبوون|لەدایک\s+بوون|باری\s+خێزانی|باری\s+کۆمەڵایەتی|ڕەگەزنامە|ئایین"
))
_PROTECTED_LABEL_RE = re.compile(_fp(
    r"^[\s\-*•·▪●]*(?:age|sex|العمر|السن|الجنس|الدين|الحالة|تەمەن|ڕەگەز|نەتەوە|ئایین|خێزاندار|سەڵت|متزوج|أعزب)"
    r"(?:\s*[:\-]|\s*$)"
))
_CONTACT_HINT_RE = re.compile(_fp(
    r"@|https?://|www\.|linkedin|github\.com|(?<![a-z])(?:e-?mail|phone|tel|telephone|mobile|mob|cell|whatsapp"
    r"|viber|fax)(?![a-z])|\+\s?\d{2,3}[\s\-]?\d|(?<!\d)07\d{2}[\s\-]?\d{3}"
    r"|بريد|هاتف|جوال|موبايل|ئیمەیڵ|ئیمەیل|مۆبایل|تەلەفۆن|ژمارەی\s+(?:مۆبایل|تەلەفۆن)"
))
_BULLET_RE = re.compile(r"^\s*[\-*•·▪●◦‣►▶✓✔➢➤→○■□◆◇]")
_HAS_DIGIT_RE = re.compile(r"\d")
# page footers / headers ("Page 1 of 2", "صفحة ١ من ٢", "لاپەڕە 1 لە 2", "- 2 -", "1/2") are treated as blank lines
_PAGE_RE = re.compile(_fp(
    r"^\s*(?:(?:page|pg\.?|صفحة|الصفحة|لاپەڕە|لاپەڕەی|پەڕە)\s*\d{1,3}(?:\s*(?:of|/|من|لە|-)\s*\d{1,3})?"
    r"|-?\s*\d{1,3}\s*(?:/|of)\s*\d{1,3}\s*-?|-\s*\d{1,3}\s*-)\s*$"
))


@dataclass
class Line:
    idx: int
    raw: str
    text: str                       # original line, stripped (used verbatim as evidence)
    norm: str                       # normalised copy of `raw`
    imap: list[int] | None          # normalised index -> raw index (None = identity)
    section: str = "header"
    heading: str | None = None      # section key when this line is a heading
    inline: bool = False            # heading with content on the same line
    content_from: int = 0           # offset in `norm` where the content of an inline heading starts
    protected: bool = False
    contact: bool = False
    bullet: bool = False
    blank: bool = False

    @property
    def words(self) -> int:
        return len(self.text.split())


def prepare_lines(text: str) -> list[Line]:
    """Split the CV into normalised lines and assign each line to a section by its headings."""
    lines: list[Line] = []
    section = "header"
    for i, raw in enumerate((text or "").splitlines()):
        stripped = raw.strip()
        if not stripped:
            lines.append(Line(i, raw, "", "", None, section, blank=True))
            continue
        norm, imap = _norm_line(raw)
        if _PAGE_RE.match(norm):
            lines.append(Line(i, raw, "", "", None, section, blank=True))
            continue
        ln = Line(i, raw, stripped, norm, imap, section)
        head = _detect_heading(norm)
        if head:
            key, content_from, inline = head
            ln.heading, ln.content_from, ln.inline, ln.section = key, content_from, inline, key
            if not inline:
                section = key
        ln.protected = bool(_PROTECTED_ANY_RE.search(norm) or _PROTECTED_LABEL_RE.match(norm))
        ln.contact = bool(_CONTACT_HINT_RE.search(norm))
        ln.bullet = bool(_BULLET_RE.match(norm))
        lines.append(ln)
    return lines


# ----------------------------------------------------------------------------------------------------------------
# Date patterns
# ----------------------------------------------------------------------------------------------------------------
_YEAR = r"(?:19[5-9]\d|20\d\d)"
_MON_EN = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
           r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?(?![a-z])")
_EN_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
              "oct": 10, "nov": 11, "dec": 12}

# Arabic (Egyptian/Gulf + Levantine/Iraqi) and Kurdish Sorani month names, natural spelling (folded below).
_MONTHS_AR_CKB: dict[int, list[str]] = {
    1: [r"كانون\s*(?:ال)?ثاني", r"کانو+نی\s*دو+ە?م", r"يناير"],
    2: [r"شباط", r"شو+بات", r"فبراير"],
    3: [r"آذار", r"ئازار", r"مارس"],
    4: [r"نيسان", r"[أإا]بريل"],
    5: [r"أيار", r"ئایار", r"مايو", r"مايس"],
    6: [r"حزيران", r"حو+زە?یران", r"يوني[وة]"],
    7: [r"تە?م+وز", r"يولي[وة]"],
    8: [r"آب", r"ئاب", r"[أا]غسطس"],
    9: [r"أيلول", r"ئە?یلو+ل", r"سبتمبر"],
    10: [r"تشرين\s*(?:ال)?[أا]ول", r"تشرینی\s*یە?کە?م", r"[أا]كتوبر"],
    11: [r"تشرين\s*(?:ال)?ثاني", r"تشرینی\s*دو+ە?م", r"نوفمبر"],
    12: [r"كانون\s*(?:ال)?[أا]ول", r"کانو+نی\s*یە?کە?م", r"ديسمبر"],
}


def _alts_sorted(alts: list[str]) -> list[str]:
    # multi-word names first, then longer ones (regex alternation takes the first alternative that matches)
    return sorted(alts, key=lambda a: ("\\s" not in a, -len(a)))


_ALL_AR_ALTS = _alts_sorted([_fp(a) for alts in _MONTHS_AR_CKB.values() for a in alts])
_MON_ARCKB = r"(?:" + "|".join(_ALL_AR_ALTS) + r")ی?(?!\w)"
_MONTH = rf"(?:(?<![a-z]){_MON_EN}|(?<!\w){_MON_ARCKB})"
_MON_LOOKUP_RE = re.compile(
    r"(?<![a-z])(?P<en>" + _MON_EN + r")|" + "|".join(
        rf"(?<!\w)(?P<m{n}>" + "|".join(_alts_sorted([_fp(a) for a in alts])) + r")ی?(?!\w)"
        for n, alts in _MONTHS_AR_CKB.items()
    )
)
_DAYP = r"(?:(?<!\d)[0-3]?\d(?:st|nd|rd|th)?[\s/.\-]+)?"
_DATE = (
    rf"(?:{_DAYP}{_MONTH}[\s,.\-/']*{_YEAR}(?!\d)"
    rf"|(?<!\d)\d{{1,2}}[/.\-]\d{{1,2}}[/.\-]{_YEAR}(?!\d)"
    rf"|(?<!\d){_YEAR}[/.\-]\d{{1,2}}[/.\-]\d{{1,2}}(?!\d)"
    rf"|(?<!\d)\d{{1,2}}[/.\-]{_YEAR}(?!\d)"
    rf"|(?<!\d){_YEAR}[/.\-]\d{{1,2}}(?!\d)"
    rf"|(?<!\d){_YEAR}(?!\d))"
)
_SEP = _fp(
    r"(?:\s*(?:--?|~|/|→)\s*|\s+(?:to|till|until|through|thru|إلى|الى|حتى|لغاية|لغايت|بۆ|تا|هەتا|تاوەکو)\s+)"
)
_PRESENT = _fp(
    r"(?:present|current(?:ly)?|now|ongoing|today|till\s+date|to\s+date|till\s+now|until\s+now|up\s+to\s+now|date"
    r"|حتى\s+الآن|لحد\s+الآن|لغاية\s+الآن|إلى\s+الآن|الى\s+الآن|إلى\s+اليوم|حتى\s+اليوم|للآن|الآن|حاليا"
    r"|الوقت\s+الحاضر|مستمر|هەتا\s+ئێستا|تا\s+ئێستا|تاوەکو\s+ئێستا|ئێستا(?:ش)?|بەردەوام)(?!\w)"
)
_PRESENT_REV = _fp(r"(?:present|current|حتى\s+الآن|الآن|حاليا|هەتا\s+ئێستا|تا\s+ئێستا|ئێستا)(?!\w)")

_RANGE_RE = re.compile(
    _fp(r"(?:(?:from|since|من|منذ|لە)\s+)?") + rf"(?P<a>{_DATE})(?:\s*" + _fp(r"ە?وە") + r"(?!\w))?"
    + rf"{_SEP}(?P<b>{_DATE}|{_PRESENT})"
    + rf"|(?P<p>{_PRESENT_REV}){_SEP}(?P<c>{_DATE})"
)
_SINCE_RE = re.compile(
    _fp(r"(?:since|منذ)\s+") + rf"(?P<s>{_DATE})"
    + _fp(r"|(?<!\w)لە\s+") + rf"(?P<k>{_DATE})\s*" + _fp(r"ە?وە(?!\w)")
)
_DATE_RE = re.compile(_DATE)
_YEAR_RE = re.compile(rf"(?<!\d){_YEAR}(?!\d)")
_DMY_RE = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})")
_YMD_RE = re.compile(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})")
_MY_RE = re.compile(r"(\d{1,2})[/.\-](\d{4})")
_YM_RE = re.compile(r"(\d{4})[/.\-](\d{1,2})")

# keyword groups used for classification (folded patterns)
_DEG_PHD = r"(?<![a-z])(?:ph\.?\s?d|doctorate|dphil|d\.phil)(?![a-z])|دكتورا|دکتۆرا"
_DEG_MASTER = (r"(?<![a-z])(?:m\.?\s?sc|msc|m\.\s?a\.?|ma|mba|m\.?\s?eng|meng|m\.?\s?tech|mtech|llm|master'?s?"
               r"|masters|postgraduate)(?![a-z])|ماجستير|ماستەر|ماستەر|ماستر")
_DEG_BACHELOR = (r"(?<![a-z])(?:b\.?\s?sc|bsc|b\.\s?a\.?|ba|b\.?\s?eng|beng|b\.?\s?tech|btech|bba|llb|b\.?\s?ed"
                 r"|bachelor'?s?|bachelors|undergraduate)(?![a-z])|بكالوريوس|بەکالۆریۆس|بەکالۆریوس|ليسانس")
_DEG_DIPLOMA = r"(?<![a-z])(?:diploma|associate\s+degree)(?![a-z])|دبلوم|دیپلۆم|دبلۆم"
_DEG_HS = (r"(?<![a-z])(?:high\s+school|secondary\s+school|preparatory\s+school)(?![a-z])"
           r"|ثانوية|إعدادية|اعدادية|ئامادەیی")
_LEVEL_RES = [
    ("phd", re.compile(_fp(_DEG_PHD))),
    ("master", re.compile(_fp(_DEG_MASTER))),
    ("bachelor", re.compile(_fp(_DEG_BACHELOR))),
    ("diploma", re.compile(_fp(_DEG_DIPLOMA))),
    ("high_school", re.compile(_fp(_DEG_HS))),
]
_EDU_HINT_RE = re.compile(_fp(
    "|".join([_DEG_PHD, _DEG_MASTER, _DEG_BACHELOR, _DEG_DIPLOMA, _DEG_HS])
    + r"|(?<![a-z])(?:university|college|institute|faculty|academy|school|degree|graduated|graduation)(?![a-z])"
    + r"|جامعة|كلية|معهد|زانکۆ|کۆلێژ|پەیمانگا|فاکەڵتی|قوتابخانە|مدرسة"
))
_PART_TIME_RE = re.compile(_fp(
    r"(?<![a-z])(?:part[\s\-]?time|freelanc\w*|self[\s\-]employed|contract(?:or)?|consultant|volunteer\w*"
    r"|temporary|seasonal|remote\s+contract)(?![a-z])"
    r"|دوام\s+جزئي|عمل\s+حر|مستقل|تطوع\w*|نیوەکات|نیوە\s+کات|پارت\s*تایم|فریلانس|سەربەخۆ|خۆبەخش\w*"
))
_EXPECTED_RE = re.compile(_fp(
    r"(?<![a-z])(?:expected|exp\.|anticipated|in\s+progress|ongoing|pursuing|candidate|current(?:ly)?|present)"
    r"(?![a-z])|متوقع|مرتقب|قيد\s+الدراسة|حاليا|چاوەڕوانکراو|چاوەڕوان|بەردەوام|ئێستا"
))
_TITLE_STRIP_RE = re.compile(r"^[\s|,;:\-–—()\[\]{}•·*/\\]+|[\s|,;:\-–—()\[\]{}•·*/\\]+$")
_TITLE_LEAD_WORDS_RE = re.compile(r"^(?:from|since|من|منذ|لە|له)\s+", re.I)


# ----------------------------------------------------------------------------------------------------------------
# Spans
# ----------------------------------------------------------------------------------------------------------------
@dataclass
class Span:
    """A parsed date range (or single graduation date) with month-index bounds and its context."""
    s_lo: int
    s_hi: int
    s_exp: int
    e_lo: int                 # exclusive end month index (earliest possible)
    e_hi: int                 # exclusive end month index (latest possible)
    e_exp: int                # exclusive end month index (expected)
    ongoing: bool
    single: bool
    start_txt: str
    end_txt: str | None       # None when ongoing
    line_idx: int
    line: str                 # original stripped line (evidence)
    section: str
    kind: str = "other"
    title: str = ""
    remainder_norm: str = ""  # normalised own line without the date text
    remainder_text: str = ""  # original own line without the date text
    ctx: list[int] = field(default_factory=list)   # indices of nearby title lines
    expected: bool = False
    part_time: bool = False
    level: str = ""
    reversed: bool = False
    future_start: bool = False
    fmt: str = ""             # date style of the first date ("mon_short", "mon_long", "mm/yyyy", "ar_eg", ...)
    date_text: str = ""       # verbatim date text of the original line

    @property
    def months(self) -> int:
        return max(0, self.e_exp - self.s_exp)

    def display(self) -> tuple[str, str | None]:
        return self.start_txt, self.end_txt


def month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def _parse_token(tok: str, max_year: int) -> tuple[int, int | None] | None:
    """'jan 2019' / '03/2017' / '2017-03' / '2019' / 'کانوونی دووهم 2020' -> (year, month | None)."""
    tok = tok.strip()
    years = _YEAR_RE.findall(tok)
    if not years:
        return None
    month: int | None = None
    m = _MON_LOOKUP_RE.search(tok)
    if m:
        y = int(years[-1])
        if m.lastgroup == "en":
            month = _EN_MONTHS.get(m.group("en")[:3])
        else:
            month = int(m.lastgroup[1:])
    else:
        mm = _DMY_RE.fullmatch(tok)
        if mm:
            a, b, y = int(mm.group(1)), int(mm.group(2)), int(mm.group(3))
            month = b if 1 <= b <= 12 else (a if 1 <= a <= 12 else None)
            if month is None:
                return None
        else:
            mm = _YMD_RE.fullmatch(tok) or _YM_RE.fullmatch(tok)
            if mm:
                y, month = int(mm.group(1)), int(mm.group(2))
            else:
                mm = _MY_RE.fullmatch(tok)
                if mm:
                    month, y = int(mm.group(1)), int(mm.group(2))
                else:
                    y = int(years[-1])
            if month is not None and not 1 <= month <= 12:
                return None
    if not 1950 <= y <= max_year:
        return None
    return y, month


def _fmt(y: int, m: int | None) -> str:
    return f"{m:02d}/{y}" if m else str(y)


_AR_EG_MONTH_RE = re.compile(_fp(r"يناير|فبراير|مارس|[أإا]بريل|مايو|يوني[وة]|يولي[وة]|[أا]غسطس|سبتمبر|[أا]كتوبر"
                                 r"|نوفمبر|ديسمبر"))


def _token_style(tok: str) -> str:
    """Writing style of one date token (used to spot inconsistent date formats between roles)."""
    tok = tok.strip()
    m = _MON_LOOKUP_RE.search(tok)
    if m:
        if m.lastgroup == "en":
            w = m.group("en").rstrip(".")
            if w == "may":
                return "mon_any"                  # same in the short and the long style
            return "mon_short" if len(w) == 3 or w == "sept" else "mon_long"
        return "month_eg" if _AR_EG_MONTH_RE.search(m.group(0)) else "month_name"
    if _DMY_RE.fullmatch(tok):
        return "dd/mm/yyyy"
    if _YMD_RE.fullmatch(tok) or _YM_RE.fullmatch(tok):
        return "yyyy/mm"
    if _MY_RE.fullmatch(tok):
        return "mm/yyyy"
    return "yyyy"


def _make_span(a: tuple[int, int | None], b: tuple[int, int | None] | None, today_idx: int) -> Span:
    ya, ma = a
    if ma:
        s_lo = s_hi = s_exp = ya * 12 + ma - 1
    else:
        s_lo, s_hi, s_exp = ya * 12, ya * 12 + 11, ya * 12 + 6
    if b is None:                                    # ongoing
        e_lo = e_hi = e_exp = max(today_idx + 1, s_lo + 1)
        end_txt = None
    else:
        yb, mb = b
        if mb:
            e_lo = e_hi = e_exp = yb * 12 + mb
        else:
            e_lo, e_hi, e_exp = yb * 12 + 1, yb * 12 + 12, yb * 12 + 6
        end_txt = _fmt(yb, mb)
        if not ma and not mb and ya == yb:
            s_exp, e_exp = ya * 12 + 3, ya * 12 + 9
    rev = e_hi <= s_lo
    if not rev and s_exp >= e_exp:
        e_exp = min(e_hi, s_exp + 1)
        if s_exp >= e_exp:
            s_exp = max(s_lo, e_exp - 1)
    return Span(s_lo, s_hi, s_exp, e_lo, e_hi, e_exp, b is None, False, _fmt(ya, ma), end_txt,
                -1, "", "", reversed=rev, future_start=s_lo > today_idx)


def _make_single(tok: tuple[int, int | None], today_idx: int) -> Span:
    y, m = tok
    if m:
        e_lo = e_hi = e_exp = y * 12 + m
    else:
        e_lo, e_hi, e_exp = y * 12 + 1, y * 12 + 12, y * 12 + 6
    txt = _fmt(y, m)
    return Span(e_lo - 1, e_hi - 1, e_exp - 1, e_lo, e_hi, e_exp, False, True, txt, txt, -1, "", "",
                future_start=False)


def _orig_slice(ln: Line, a: int, b: int) -> tuple[int, int]:
    if ln.imap is None:
        return a, b
    if a >= len(ln.imap):
        return len(ln.raw), len(ln.raw)
    return ln.imap[a], (ln.imap[b - 1] + 1 if b > 0 else 0)


def _remainder(ln: Line, cuts: list[tuple[int, int]]) -> tuple[str, str]:
    """Own line without the matched date text: (normalised, original)."""
    norm = ln.norm
    raw = ln.raw
    n_parts, r_parts = [], []
    pn = pr = 0
    for a, b in sorted(cuts):
        oa, ob = _orig_slice(ln, a, b)
        n_parts.append(norm[pn:a])
        r_parts.append(raw[pr:oa])
        pn, pr = b, ob
    n_parts.append(norm[pn:])
    r_parts.append(raw[pr:])
    n = " ".join(p for p in n_parts)
    cleaned = []
    for p in r_parts:
        p = "".join(ch for ch in p if ch not in _DELETABLE)
        p = _TITLE_LEAD_WORDS_RE.sub("", _TITLE_STRIP_RE.sub("", p))
        p = _TITLE_STRIP_RE.sub("", p)
        if p:
            cleaned.append(p)
    r = " | ".join(cleaned)
    n = _TITLE_LEAD_WORDS_RE.sub("", _TITLE_STRIP_RE.sub("", n))
    return _WS_RE.sub(" ", n).strip(), _WS_RE.sub(" ", r).strip()


def _letters(s: str) -> int:
    return sum(1 for ch in s if ch.isalpha())


def _level(text_norm: str) -> str:
    for name, rx in _LEVEL_RES:
        if rx.search(text_norm):
            return name
    return ""


_ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def _mostly_rtl(lines: list[Line]) -> bool:
    arabic = sum(len(_ARABIC_SCRIPT_RE.findall(ln.text)) for ln in lines)
    latin = sum(len(_LATIN_RE.findall(ln.text)) for ln in lines)
    return arabic > latin


def extract_spans(lines: list[Line], today: date, visual_order: bool = False) -> list[Span]:
    """All date ranges of the CV (protected / contact / personal-section lines are skipped).

    visual_order: the text comes from OCR. Tesseract returns number runs of right-to-left lines in *visual*
    order, so "2015 - 2019" typed in an Arabic/Kurdish line comes back as "2019 - 2015". With this flag a
    reversed range on an Arabic-script line is read in swapped order instead of being reported as impossible."""
    max_year = today.year + 6
    today_idx = month_index(today)
    rtl_doc = visual_order and _mostly_rtl(lines)
    has_exp_heading = any(ln.heading == "experience" and not ln.inline for ln in lines)
    has_edu_heading = any(ln.heading == "education" for ln in lines)
    spans: list[Span] = []
    date_lines: set[int] = set()

    for ln in lines:
        if ln.blank or ln.protected or ln.contact or ln.section == "personal":
            continue
        if ln.heading and not ln.inline:
            continue
        norm = ln.norm
        if not _HAS_DIGIT_RE.search(norm):
            continue
        cuts: list[tuple[int, int]] = []
        found: list[Span] = []
        for m in _RANGE_RE.finditer(norm):
            if m.group("a") is not None:
                a = _parse_token(m.group("a"), max_year)
                bt = m.group("b")
                if a is None:
                    continue
                if _DATE_RE.fullmatch(bt.strip()):
                    b = _parse_token(bt, max_year)
                    if b is None:
                        continue
                    sp = _make_span(a, b, today_idx)
                    if (sp.reversed and rtl_doc and not _LATIN_RE.search(ln.text)):
                        sp = _make_span(b, a, today_idx)
                else:
                    sp = _make_span(a, None, today_idx)
            else:
                c = _parse_token(m.group("c"), max_year)
                if c is None:
                    continue
                sp = _make_span(c, None, today_idx)
            sp.fmt = _token_style(m.group("a") if m.group("a") is not None else m.group("c"))
            oa, ob = _orig_slice(ln, m.start(), m.end())
            sp.date_text = ln.raw[oa:ob].strip()
            cuts.append((m.start(), m.end()))
            found.append(sp)
        if not found:
            m = _SINCE_RE.search(norm)
            if m:
                tok = _parse_token(m.group("s") or m.group("k"), max_year)
                if tok is not None:
                    found.append(_make_span(tok, None, today_idx))
                    cuts.append((m.start(), m.end()))
        if not found:
            # single graduation date on an education line ("BSc Computer Science, 2015")
            edu_line = ln.section == "education" or (ln.section in ("header", "summary") and _EDU_HINT_RE.search(norm))
            if edu_line:
                best = None
                best_m = None
                for m in _DATE_RE.finditer(norm):
                    tok = _parse_token(m.group(0), max_year)
                    if tok is not None and (best is None or (tok[0], tok[1] or 0) >= (best[0], best[1] or 0)):
                        best, best_m = tok, m
                if best is not None:
                    sp = _make_single(best, today_idx)
                    found.append(sp)
                    cuts.append((best_m.start(), best_m.end()))
        if not found:
            continue
        rem_n, rem_r = _remainder(ln, cuts)
        for sp in found:
            sp.line_idx, sp.line, sp.section = ln.idx, ln.text, ln.section
            sp.remainder_norm, sp.remainder_text = rem_n, rem_r
            spans.append(sp)
        date_lines.add(ln.idx)

    # second pass: title context + classification
    n = len(lines)
    for sp in spans:
        i = sp.line_idx
        sec = sp.section
        own_title = _letters(sp.remainder_text) >= 3
        ctx: list[int] = []
        j = i - 1
        while j >= 0 and len(ctx) < 2:
            lj = lines[j]
            if lj.blank or lj.heading or lj.bullet or lj.protected or lj.contact or j in date_lines:
                break
            if lj.section != sec or lj.words > 12:
                break
            ctx.append(j)
            j -= 1
        if not own_title and not ctx and i + 1 < n:
            lk = lines[i + 1]
            if not (lk.blank or lk.heading or lk.bullet or lk.protected or lk.contact or (i + 1) in date_lines) \
                    and lk.section == sec and lk.words <= 12:
                ctx.append(i + 1)
        sp.ctx = ctx
        titles = []
        for k in sorted(ctx):
            if k < i:
                titles.append(lines[k].text)
        if own_title:
            titles.append(sp.remainder_text)
        for k in ctx:
            if k > i:
                titles.append(lines[k].text)
        sp.title = " – ".join(_TITLE_STRIP_RE.sub("", t) for t in titles)[:120]
        ctx_norm = " ".join([sp.remainder_norm] + [lines[k].norm for k in ctx])
        if sec == "experience":
            sp.kind = "work"
        elif sec == "education":
            sp.kind = "education"
        elif not has_exp_heading and sec in ("header", "summary", "other"):
            # CV without a recognisable experience heading: classify by keywords
            sp.kind = "education" if _EDU_HINT_RE.search(ctx_norm) else ("other" if sp.single else "work")
        elif sec == "header" and not has_edu_heading and _EDU_HINT_RE.search(ctx_norm):
            sp.kind = "education"
        else:
            sp.kind = "other"
        if sp.single and sp.kind != "education":
            sp.kind = "other"
        sp.part_time = bool(_PART_TIME_RE.search(ctx_norm))
        if sp.kind == "education":
            sp.level = _level(ctx_norm)
            sp.expected = bool(_EXPECTED_RE.search(ctx_norm))
    return spans


def _first_day(idx: int) -> date:
    y, m0 = divmod(idx, 12)
    return date(y, m0 + 1, 1)


def _last_day(excl_idx: int) -> date:
    y, m0 = divmod(excl_idx - 1, 12)
    return date(y, m0 + 1, calendar.monthrange(y, m0 + 1)[1])


def span_to_range(sp: Span) -> DateRange:
    """Public DateRange view of a span (expected dates; end None = ongoing)."""
    if sp.single:
        d = _last_day(sp.e_exp)
        start, end = d, d
    else:
        start = _first_day(sp.s_exp)
        end = None if sp.ongoing else _last_day(sp.e_exp)
    kind = sp.kind if sp.kind in ("work", "education") else "other"
    return DateRange(start=start, end=end, line=sp.line, kind=kind, title_hint=sp.title)


def parse_date_ranges(text: str, today: date) -> list[DateRange]:
    """Every date range of a CV, classified as work / education / other by its section and nearby keywords."""
    return [span_to_range(sp) for sp in extract_spans(prepare_lines(text), today)]
