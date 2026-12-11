"""Small multilingual lexicons (EN / AR / CKB) used by features.py and engine.py.

Everything is matched on `dates.fold()`-ed text (digits, letter variants and case folded), so spelling variants of
Arabic/Kurdish letters (ي/ی, ك/ک, ە/ه, ڕ/ر ...) match. None of these lists describes a person (no protected
attributes): they cover skills, language *requirements* of a job, proficiency levels, degree levels and city names.
"""
from __future__ import annotations

import re

from .dates import fold

# ------------------------------------------------------------------------------------------------ boundaries
_ARABIC_CHAR_RE = re.compile(r"[؀-ۿ]")


def has_arabic_script(s: str) -> bool:
    return bool(_ARABIC_CHAR_RE.search(s or ""))


def contains_term(hay_f: str, term_f: str) -> bool:
    """`term_f` occurs in the folded text `hay_f`. Latin terms need word boundaries (letters, digits, + and #);
    Arabic-script terms are matched as substrings (prefixes like ال/و/ب and Kurdish suffixes attach to words)."""
    if not term_f or not hay_f:
        return False
    if has_arabic_script(term_f):
        return len(term_f) >= 2 and term_f in hay_f
    n = len(term_f)
    start = 0
    while True:
        i = hay_f.find(term_f, start)
        if i < 0:
            return False
        before = hay_f[i - 1] if i > 0 else " "
        after = hay_f[i + n] if i + n < len(hay_f) else " "
        if not (before.isascii() and (before.isalnum() or before in "+#")) and \
                not (after.isascii() and (after.isalnum() or after in "+#")):
            return True
        start = i + 1


# ------------------------------------------------------------------------------------------------ skills
# Common aliases and Arabic-script transliterations of technical skills. Groups are symmetric.
SKILL_ALIAS_GROUPS: list[set[str]] = [
    {"python", "پایتۆن", "پایثۆن", "پایتون", "بايثون", "بايثن", "پايثون", "بیتون"},
    {"java", "جاڤا", "جافا"},
    {"javascript", "js", "جاڤاسکریپت", "جاڤا سکریپت", "جافا سكريبت", "جافاسكريبت"},
    {"typescript", "ts", "تایپسکریپت", "تايب سكريبت"},
    {"sql", "ئێس کیو ئێڵ", "اس كيو ال"},
    {"mysql", "مای ئێس کیو ئێڵ", "ماي اس كيو ال"},
    {"postgresql", "postgres", "psql"},
    {"excel", "ms excel", "microsoft excel", "ئێکسڵ", "ئێکسل", "ئیکسڵ", "إكسل", "اكسل", "اکسل"},
    {"word", "ms word", "microsoft word", "وۆرد", "وورد"},
    {"powerpoint", "ms powerpoint", "microsoft powerpoint", "پاوەرپۆینت", "باوربوينت", "بوربوينت"},
    {"ms office", "microsoft office", "office", "ئۆفیس", "أوفيس", "اوفيس", "مايكروسوفت أوفيس"},
    {"autocad", "auto cad", "ئۆتۆکاد", "أوتوكاد", "اوتوكاد", "اوتوکاد"},
    {"revit", "ریڤیت", "ريفيت"},
    {"photoshop", "adobe photoshop", "فۆتۆشۆپ", "فوتوشوب"},
    {"illustrator", "adobe illustrator", "ئیلەستراتۆر", "اليستريتور", "إليستريتور"},
    {"linux", "لینوکس", "لينكس"},
    {"docker", "دۆکەر", "دوكر"},
    {"git", "github", "gitlab", "گیت", "جيت"},
    {"html", "html5"}, {"css", "css3"},
    {"php", "پی ئێچ پی", "بي اتش بي"},
    {"c#", "csharp", "سی شارپ", "سي شارب"},
    {"c++", "cpp", "سی پلەس پلەس", "سي بلس بلس"},
    {"react", "reactjs", "react.js", "ڕیاکت", "رياكت"},
    {"node", "nodejs", "node.js"},
    {"flask", "فلاسک", "فلاسك"},
    {"django", "جانگۆ", "جانغو", "دجانغو"},
    {"kubernetes", "k8s"},
    {"rest", "rest api", "rest apis", "restful", "restful api"},
    {"machine learning", "ml", "فێربوونی ئامێر", "تعلم الآلة", "التعلم الآلي"},
    {"power bi", "powerbi"},
    {"oracle", "ئۆراکڵ", "أوراكل", "اوراكل"},
    {"sap", "ساپ"},
    {"quickbooks", "کویک بووکس", "كويك بوكس"},
    {"cisco", "سیسکۆ", "سيسكو"},
    {"mikrotik", "مایکرۆتیک", "مايكروتك"},
    {"windows server", "ویندۆز سێرڤەر", "ويندوز سيرفر"},
    {"aws", "amazon web services"}, {"azure", "microsoft azure"}, {"gcp", "google cloud"},
]
_ALIAS_INDEX: dict[str, set[str]] = {}
for _g in SKILL_ALIAS_GROUPS:
    _fg = {fold(a) for a in _g}
    for _a in _fg:
        _ALIAS_INDEX.setdefault(_a, set()).update(_fg)


def skill_variants(skill: str) -> set[str]:
    """Folded surface forms of a skill: itself, compact form, parts of 'A/B', known aliases/transliterations."""
    base = fold(skill or "").strip()
    base = re.sub(r"\s+", " ", base)
    if not base:
        return set()
    v = {base}
    compact = re.sub(r"[\s.\-]+", "", base)
    if len(compact) >= 2 and not has_arabic_script(compact):
        v.add(compact)
    for prefix in ("ms ", "microsoft ", "adobe ", "apache ", "google "):
        if base.startswith(prefix) and len(base) > len(prefix) + 1:
            v.add(base[len(prefix):])
    paren = re.sub(r"\s*\([^)]*\)\s*", " ", base).strip()
    if paren and paren != base:
        v.add(paren)
    if "/" in base:
        v.update(p.strip() for p in base.split("/") if len(p.strip()) >= 2)
    for a in list(v):
        v.update(_ALIAS_INDEX.get(a, ()))
    return {x for x in v if x}


def mentions_skill(text_f: str, variants: set[str]) -> bool:
    return any(contains_term(text_f, t) for t in variants)


# ------------------------------------------------------------------------------------------------ languages
# canonical language -> surface names (EN / AR / CKB and common variants)
LANGUAGE_NAMES: dict[str, list[str]] = {
    "english": ["english", "انجليزي", "الإنجليزية", "الانجليزية", "إنجليزية", "انجليزية", "الإنكليزية",
                "الانكليزية", "إنكليزية", "انكليزي", "ئینگلیزی", "ئینگلیزی", "ئینگلیزیی", "ینگلیزی"],
    "arabic": ["arabic", "العربية", "عربية", "عربي", "عەرەبی", "عەرەبیی", "عه‌ره‌بی"],
    "kurdish": ["kurdish", "sorani", "kurmanji", "الكردية", "كردية", "كردي", "الكوردية", "كوردي", "کوردی",
                "کوردیی", "سۆرانی", "کرمانجی"],
    "turkish": ["turkish", "التركية", "تركية", "تركي", "تورکی"],
    "persian": ["persian", "farsi", "الفارسية", "فارسية", "فارسي", "فارسی"],
    "french": ["french", "الفرنسية", "فرنسية", "فرنسي", "فەڕەنسی"],
    "german": ["german", "الألمانية", "ألمانية", "ألماني", "ئەڵمانی"],
    "spanish": ["spanish", "الإسبانية", "اسبانية", "ئیسپانی"],
    "russian": ["russian", "الروسية", "ڕووسی"],
    "syriac": ["syriac", "assyrian", "السريانية", "سریانی"],
}
_LANG_TERMS: list[tuple[str, str]] = sorted(
    ((fold(n), key) for key, names in LANGUAGE_NAMES.items() for n in names), key=lambda t: -len(t[0]))


def canonical_language(name: str) -> str:
    """'Kurdish (Sorani)' / 'کوردی' / 'العربية' -> 'kurdish' / 'arabic'; unknown -> folded name itself."""
    f = fold(name or "").strip()
    for term, key in _LANG_TERMS:
        if contains_term(f, term):
            return key
    return f


def languages_in(text_f: str) -> list[str]:
    """Canonical languages named in a folded text (order of first appearance)."""
    found: list[tuple[int, str]] = []
    for term, key in _LANG_TERMS:
        if key in (k for _, k in found):
            continue
        i = text_f.find(term)
        if i >= 0 and contains_term(text_f, term):
            found.append((i, key))
    return [k for _, k in sorted(found)]


# proficiency phrase -> credit (native/fluent/advanced 1.0, working 0.8, conversational 0.6, basic 0.3)
PROFICIENCY: list[tuple[str, float]] = [
    # 1.0
    ("native", 1.0), ("mother tongue", 1.0), ("first language", 1.0), ("fluent", 1.0), ("fluency", 1.0),
    ("advanced", 1.0), ("proficient", 1.0), ("excellent", 1.0), ("bilingual", 1.0), ("c1", 1.0), ("c2", 1.0),
    ("اللغة الأم", 1.0), ("لغة أم", 1.0), ("لغتي الأم", 1.0), ("اللغة الام", 1.0), ("بطلاقة", 1.0),
    ("طلاقة", 1.0), ("متقدم", 1.0), ("ممتاز", 1.0), ("متقن", 1.0), ("زمانی دایک", 1.0), ("زمانی دایکم", 1.0),
    ("بە ڕەوانی", 1.0), ("ڕەوان", 1.0), ("پێشکەوتوو", 1.0), ("نایاب", 1.0),
    # 0.8
    ("professional working", 0.8), ("working proficiency", 0.8), ("upper intermediate", 0.8),
    ("upper-intermediate", 0.8), ("very good", 0.8), ("b2", 0.8), ("مستوى عمل", 0.8), ("احترافي", 0.8),
    ("فوق المتوسط", 0.8), ("جيد جدا", 0.8), ("جيد جداً", 0.8), ("ئاستی کاری", 0.8), ("کاری پیشەیی", 0.8),
    ("زۆر باش", 0.8), ("سەرووی مامناوەند", 0.8),
    # 0.6
    ("intermediate", 0.6), ("conversational", 0.6), ("good", 0.6), ("b1", 0.6), ("moderate", 0.6),
    ("محادثة", 0.6), ("متوسط", 0.6), ("جيد", 0.6), ("گفتوگۆ", 0.6), ("مامناوەند", 0.6), ("باش", 0.6),
    # 0.3
    ("basic", 0.3), ("elementary", 0.3), ("beginner", 0.3), ("a1", 0.3), ("a2", 0.3), ("limited", 0.3),
    ("مبتدئ", 0.3), ("أساسي", 0.3), ("ضعيف", 0.3), ("سەرەتایی", 0.3), ("لاواز", 0.3),
]
_PROF_TERMS = sorted(((fold(p), c) for p, c in PROFICIENCY), key=lambda t: -len(t[0]))
UNKNOWN_LEVEL_CREDIT = 0.7


def proficiency_credit(text_f: str) -> float | None:
    """Credit of the first (longest) proficiency phrase in a folded text, None when no level is stated."""
    for term, credit in _PROF_TERMS:
        if contains_term(text_f, term):
            return credit
    return None


# ------------------------------------------------------------------------------------------------ degrees
EDU_RANK = {"any": 0, "high_school": 1, "diploma": 2, "bachelor": 3, "master": 4, "phd": 5}
_DEGREE_PATTERNS = [
    ("phd", r"(?<![a-z])(?:ph\.?\s?d|doctorate|doctoral|dphil|d\.phil)(?![a-z])|دكتورا|دکتورا|دکتۆرا"),
    ("master", r"(?<![a-z])(?:m\.?\s?sc|msc|m\.\s?a\.|mba|m\.?\s?eng|meng|m\.?\s?tech|mtech|llm|master'?s?|masters"
               r"|postgraduate)(?![a-z])|ماجستير|ماستەر|ماستر|ماجستێر"),
    ("bachelor", r"(?<![a-z])(?:b\.?\s?sc|bsc|b\.\s?a\.|b\.?\s?eng|beng|b\.?\s?tech|btech|bba|llb|b\.?\s?ed"
                 r"|bachelor'?s?|bachelors|undergraduate)(?![a-z])|بكالوريوس|بکالوریوس|بەکالۆریۆس|بەکالۆریوس|ليسانس"),
    ("diploma", r"(?<![a-z])(?:diploma|associate\s+degree|associate'?s\s+degree)(?![a-z])|دبلوم|دیپلۆم|دبلۆم|دیپلوم"),
    ("high_school", r"(?<![a-z])(?:high\s+school|secondary\s+school|preparatory\s+school|baccalaureate)(?![a-z])"
                    r"|ثانوية|الثانوية|إعدادية|اعدادية|ئامادەیی|دواناوەندی"),
]
_DEGREE_RES = [(lvl, re.compile(fold(p))) for lvl, p in _DEGREE_PATTERNS]
# "High School Diploma" is a school-leaving certificate, not a (post-secondary) diploma
_SCHOOL_DIPLOMA_RE = re.compile(r"(high|secondary|preparatory)\s+school\s+(?:leaving\s+)?diploma")


def degree_level(text_f: str) -> str:
    """Highest degree level named in a folded text ('' when none)."""
    text_f = _SCHOOL_DIPLOMA_RE.sub(r"\1 school", text_f or "")
    best = ""
    for lvl, rx in _DEGREE_RES:
        if rx.search(text_f) and EDU_RANK[lvl] > EDU_RANK.get(best, 0):
            best = lvl
    return best


# ------------------------------------------------------------------------------------------------ cities
CITIES: dict[str, list[str]] = {
    "Erbil": ["erbil", "arbil", "irbil", "hawler", "hewler", "أربيل", "اربيل", "هولير", "هەولێر"],
    "Sulaymaniyah": ["sulaymaniyah", "sulaimaniyah", "sulaimani", "slemani", "sulaymani", "السليمانية",
                     "سلێمانی", "سلیمانی"],
    "Duhok": ["duhok", "dohuk", "dahuk", "دهوك", "دهۆک", "دهوک"],
    "Kirkuk": ["kirkuk", "كركوك", "کەرکووک", "کەرکوک"],
    "Halabja": ["halabja", "حلبجة", "هەڵەبجە"],
    "Zakho": ["zakho", "زاخو", "زاخۆ"],
    "Soran": ["soran", "سوران", "سۆران"],
    "Koya": ["koya", "koysinjaq", "كويه", "كويسنجق", "کۆیە"],
    "Ranya": ["ranya", "rania", "رانية", "ڕانیە"],
    "Akre": ["akre", "aqrah", "عقرة", "ئاکرێ"],
    "Kalar": ["kalar", "كلار", "کەلار"],
    "Chamchamal": ["chamchamal", "جمجمال", "چەمچەماڵ"],
    "Khanaqin": ["khanaqin", "خانقين", "خانەقین"],
    "Baghdad": ["baghdad", "بغداد", "بەغدا"],
    "Basra": ["basra", "basrah", "البصرة", "بەسرە"],
    "Mosul": ["mosul", "الموصل", "مووسڵ", "موسڵ"],
    "Najaf": ["najaf", "النجف", "نەجەف"],
    "Karbala": ["karbala", "كربلاء", "کەربەلا"],
    "Tikrit": ["tikrit", "تكريت", "تکریت"],
    "Baqubah": ["baqubah", "baquba", "بعقوبة"],
    "Hillah": ["hillah", "hilla", "الحلة"],
    "Nasiriyah": ["nasiriyah", "الناصرية"],
    "Ramadi": ["ramadi", "الرمادي"],
    "Dubai": ["dubai", "دبي", "دوبەی"],
    "Istanbul": ["istanbul", "إسطنبول", "اسطنبول", "ئەستەنبوڵ"],
    "Ankara": ["ankara", "أنقرة", "ئەنقەرە"],
    "Tehran": ["tehran", "طهران", "تاران"],
    "London": ["london", "لندن", "لەندەن"],
    "Berlin": ["berlin", "برلين", "بەرلین"],
}
_CITY_TERMS = sorted(((fold(n), city) for city, names in CITIES.items() for n in names), key=lambda t: -len(t[0]))


def find_city(text_f: str) -> str | None:
    for term, city in _CITY_TERMS:
        if contains_term(text_f, term):
            return city
    return None
