"""Templated texts of the local engine (strengths, weaknesses, summary) in English, Arabic (Modern Standard Arabic)
and Central Kurdish (Sorani, Arabic script).

Fairness: templates talk about the CV and the job requirements only - never about age, gender, marital status,
religion, ethnicity, nationality, photo or disability. Arabic sentences are phrased about "the CV" (السيرة الذاتية)
or impersonally so that no grammatical gender is assumed for the candidate.
"""
from __future__ import annotations

LANGS = ("en", "ar", "ckb")

REC_LABELS = {
    "en": {"strong_hire": "Strong hire", "interview": "Interview", "maybe": "Maybe", "reject": "Reject"},
    "ar": {"strong_hire": "توصية قوية بالتوظيف", "interview": "مقابلة", "maybe": "محتمل", "reject": "رفض"},
    "ckb": {"strong_hire": "پێشنیاری بەهێز بۆ دامەزراندن", "interview": "چاوپێکەوتن", "maybe": "ئەگەری هەیە",
            "reject": "ڕەتکردنەوە"},
}
EDU_LABELS = {
    "en": {"any": "Any", "high_school": "High school", "diploma": "Diploma", "bachelor": "Bachelor's degree",
           "master": "Master's degree", "phd": "PhD"},
    "ar": {"any": "أي مؤهل", "high_school": "الثانوية", "diploma": "الدبلوم", "bachelor": "البكالوريوس",
           "master": "الماجستير", "phd": "الدكتوراه"},
    "ckb": {"any": "هەر بڕوانامەیەک", "high_school": "ئامادەیی", "diploma": "دبلۆم", "bachelor": "بەکالۆریۆس",
            "master": "ماستەر", "phd": "دکتۆرا"},
}
LANGUAGE_LABELS = {
    "en": {"english": "English", "arabic": "Arabic", "kurdish": "Kurdish", "turkish": "Turkish",
           "persian": "Persian", "french": "French", "german": "German"},
    "ar": {"english": "الإنجليزية", "arabic": "العربية", "kurdish": "الكردية", "turkish": "التركية",
           "persian": "الفارسية", "french": "الفرنسية", "german": "الألمانية"},
    "ckb": {"english": "ئینگلیزی", "arabic": "عەرەبی", "kurdish": "کوردی", "turkish": "تورکی", "persian": "فارسی",
            "french": "فەڕەنسی", "german": "ئەڵمانی"},
}
SECTION_LABELS = {
    "en": {"experience": "Experience", "education": "Education", "skills": "Skills", "languages": "Languages"},
    "ar": {"experience": "الخبرة العملية", "education": "التعليم", "skills": "المهارات", "languages": "اللغات"},
    "ckb": {"experience": "ئەزموونی کار", "education": "خوێندن", "skills": "کارامەییەکان", "languages": "زمانەکان"},
}
_SEP = {"en": ", ", "ar": "، ", "ckb": "، "}

STRENGTHS = {
    "all_req_skills": {
        "en": "Covers all {m} required skills.",
        "ar": "تغطي السيرة الذاتية جميع المهارات المطلوبة ({m}).",
        "ckb": "هەموو {m} کارامەییە پێویستەکە لە ژیاننامەکەدا هەن.",
    },
    "req_skills": {
        "en": "Matches {n} of {m} required skills ({skills}).",
        "ar": "تستوفي السيرة الذاتية {n} من أصل {m} من المهارات المطلوبة ({skills}).",
        "ckb": "{n} لە {m} کارامەییە پێویستەکان لە ژیاننامەکەدا هەن ({skills}).",
    },
    "nice_skills": {
        "en": "Also brings nice-to-have skills: {skills}.",
        "ar": "تتضمن أيضًا مهارات إضافية مرغوبة: {skills}.",
        "ckb": "هەروەها کارامەیی زیادەی خوازراویشی تێدایە: {skills}.",
    },
    "experience_meets": {
        "en": "{years} of dated work experience, meeting the {req} required.",
        "ar": "خبرة عملية موثقة بالتواريخ مدتها {years}، وهي تلبي المطلوب ({req}).",
        "ckb": "{years} ئەزموونی کاری بە بەروارەوە هەیە، کە پێداویستییەکە ({req}) پڕ دەکاتەوە.",
    },
    "experience_years": {
        "en": "{years} of dated work experience.",
        "ar": "خبرة عملية موثقة بالتواريخ مدتها {years}.",
        "ckb": "{years} ئەزموونی کاری بە بەروارەوە هەیە.",
    },
    "relevant_roles": {
        "en": "Previous roles are closely related to this position.",
        "ar": "الأدوار الوظيفية السابقة وثيقة الصلة بهذه الوظيفة.",
        "ckb": "کارەکانی پێشوو پەیوەندییەکی نزیکیان بەم پۆستەوە هەیە.",
    },
    "education_meets": {
        "en": "Education level ({level}) meets the requirement.",
        "ar": "المستوى التعليمي ({level}) يلبي متطلبات الوظيفة.",
        "ckb": "ئاستی خوێندن ({level}) پێداویستیی پۆستەکە پڕ دەکاتەوە.",
    },
    "languages_all": {
        "en": "Lists all required languages ({langs}).",
        "ar": "تذكر السيرة الذاتية جميع اللغات المطلوبة ({langs}).",
        "ckb": "هەموو زمانە پێویستەکان لە ژیاننامەکەدا نووسراون ({langs}).",
    },
    "structure_good": {
        "en": "Well-structured CV with all the main sections.",
        "ar": "سيرة ذاتية منظمة تتضمن جميع الأقسام الرئيسية.",
        "ckb": "ژیاننامەیەکی ڕێکخراوە و هەموو بەشە سەرەکییەکانی تێدایە.",
    },
    "no_flags": {
        "en": "No timeline or consistency issues were detected.",
        "ar": "لم تُرصد مشكلات في التسلسل الزمني أو في اتساق المعلومات.",
        "ckb": "هیچ کێشەیەک لە زنجیرەی بەروارەکان یان لە ڕێکیی زانیارییەکاندا نەدۆزرایەوە.",
    },
    "contact_ok": {
        "en": "Complete and valid contact details.",
        "ar": "بيانات الاتصال مكتملة وصحيحة.",
        "ckb": "زانیارییەکانی پەیوەندیکردن تەواو و دروستن.",
    },
    "clean_writing": {
        "en": "No spelling, grammar or formatting mistakes were detected.",
        "ar": "لم تُرصد أخطاء إملائية أو نحوية أو أخطاء في التنسيق.",
        "ckb": "هیچ هەڵەیەکی ڕێنووس، ڕێزمان یان ڕێکخستن نەدۆزرایەوە.",
    },
    "dated_roles": {
        "en": "Work history is dated for {n} role(s).",
        "ar": "السجل الوظيفي مؤرخ لعدد {n} من الأدوار.",
        "ckb": "مێژووی کار بۆ {n} کار بە بەروارەوە نووسراوە.",
    },
}

WEAKNESSES = {
    "missing_req": {
        "en": "Missing required skills: {skills}.",
        "ar": "مهارات مطلوبة غير موجودة: {skills}.",
        "ckb": "ئەم کارامەییە پێویستانە لە ژیاننامەکەدا نین: {skills}.",
    },
    "experience_short": {
        "en": "{years} of dated work experience, below the {req} required.",
        "ar": "الخبرة العملية الموثقة بالتواريخ {years}، وهي أقل من المطلوب ({req}).",
        "ckb": "{years} ئەزموونی کاری بە بەروارەوە هەیە، کە لە پێداویستییەکە ({req}) کەمترە.",
    },
    "no_dated_experience": {
        "en": "No dated work experience could be found.",
        "ar": "لم يُعثر على خبرة عملية محددة بتواريخ.",
        "ckb": "هیچ ئەزموونێکی کاری بە بەروارەوە نەدۆزرایەوە.",
    },
    "claim_excess": {
        "en": "States {claimed} of experience, but the dated roles add up to {computed}.",
        "ar": "تذكر السيرة الذاتية خبرة مدتها {claimed}، بينما مجموع الأدوار المؤرخة {computed}.",
        "ckb": "ئەزموونی {claimed} نووسراوە، بەڵام کۆی ماوەی ئەو کارانەی بەرواریان هەیە دەکاتە {computed}.",
    },
    "weak_relevance": {
        "en": "Previous roles appear only loosely related to this position.",
        "ar": "تبدو الأدوار الوظيفية السابقة ضعيفة الصلة بهذه الوظيفة.",
        "ckb": "وا دیارە کارەکانی پێشوو پەیوەندییەکی کەمیان بەم پۆستەوە هەیە.",
    },
    "education_below": {
        "en": "Education level ({level}) is below the requirement ({req}).",
        "ar": "المستوى التعليمي ({level}) أدنى من المطلوب ({req}).",
        "ckb": "ئاستی خوێندن ({level}) لە ئاستی داواکراو ({req}) نزمترە.",
    },
    "education_missing": {
        "en": "No degree matching the requirement ({req}) was found.",
        "ar": "لم يُعثر على مؤهل علمي يطابق المتطلب ({req}).",
        "ckb": "هیچ بڕوانامەیەک کە لەگەڵ پێداویستییەکە ({req}) بگونجێت نەدۆزرایەوە.",
    },
    "languages_missing": {
        "en": "Required languages not listed: {langs}.",
        "ar": "لغات مطلوبة غير مذكورة: {langs}.",
        "ckb": "ئەم زمانە پێویستانە نەنووسراون: {langs}.",
    },
    "red_flags": {
        "en": "{n} possible inconsistencies to verify (see the red flags).",
        "ar": "عدد التناقضات المحتملة التي تحتاج إلى تحقق: {n} (انظر المؤشرات التحذيرية).",
        "ckb": "{n} ناتەبایی ئەگەری هەیە کە پێویستە پشتڕاست بکرێنەوە (بڕوانە ئاڵا سوورەکان).",
    },
    "mistakes": {
        "en": "{n} spelling, grammar, formatting or contact-detail mistakes.",
        "ar": "عدد الأخطاء الإملائية أو النحوية أو أخطاء التنسيق وبيانات الاتصال: {n}.",
        "ckb": "{n} هەڵەی ڕێنووس، ڕێزمان، ڕێکخستن یان زانیاریی پەیوەندیکردن.",
    },
    "missing_sections": {
        "en": "Missing sections: {sections}.",
        "ar": "أقسام ناقصة: {sections}.",
        "ckb": "ئەم بەشانە لە ژیاننامەکەدا نین: {sections}.",
    },
    "short_cv": {
        "en": "The CV is very short, so several details could not be assessed.",
        "ar": "السيرة الذاتية قصيرة جدًا، لذا تعذّر تقييم عدة تفاصيل.",
        "ckb": "ژیاننامەکە زۆر کورتە، بۆیە چەند وردەکارییەک هەڵنەسەنگێنران.",
    },
    "skills_not_evidenced": {
        "en": "Required skills not backed by the work history or projects: {skills}.",
        "ar": "مهارات مطلوبة غير مدعومة بالخبرة العملية أو المشاريع: {skills}.",
        "ckb": "ئەم کارامەییە پێویستانە بە ئەزموونی کار یان پرۆژە پشتڕاست نەکراونەتەوە: {skills}.",
    },
    "nice_missing": {
        "en": "Nice-to-have skills not found: {skills}.",
        "ar": "مهارات مرغوبة غير موجودة: {skills}.",
        "ckb": "ئەم کارامەییە زیادە خوازراوانە نەدۆزرانەوە: {skills}.",
    },
    "no_summary": {
        "en": "No profile / summary section.",
        "ar": "لا يوجد قسم للملخص المهني.",
        "ckb": "بەشی پوختەی پیشەیی تێدا نییە.",
    },
    "no_extras": {
        "en": "No projects or certifications section.",
        "ar": "لا يوجد قسم للمشاريع أو الشهادات المهنية.",
        "ckb": "بەشی پرۆژە یان بڕوانامە پیشەییەکان تێدا نییە.",
    },
}

SUMMARY = {
    "exp_title": {
        "en": "{who} {years} of dated work experience, most recently as {title}.",
        "ar": "تُظهر السيرة الذاتية{who} خبرة عملية موثقة بالتواريخ مدتها {years}، وآخر منصب فيها: {title}.",
        "ckb": "{who}{years} ئەزموونی کاری بە بەروارەوە هەیە و دوایین پۆستی «{title}» بووە.",
    },
    "exp": {
        "en": "{who} {years} of dated work experience.",
        "ar": "تُظهر السيرة الذاتية{who} خبرة عملية موثقة بالتواريخ مدتها {years}.",
        "ckb": "{who}{years} ئەزموونی کاری بە بەروارەوە هەیە.",
    },
    "no_exp": {
        "en": "No dated work experience was found in the CV.",
        "ar": "لم يُعثر في السيرة الذاتية على خبرة عملية محددة بتواريخ.",
        "ckb": "لە ژیاننامەکەدا هیچ ئەزموونێکی کاری بە بەروارەوە نەدۆزرایەوە.",
    },
    "fit": {
        "en": "The CV matches {n} of {m} required skills and the local model scores it {score}/100 ({rec}).",
        "ar": "تطابق السيرة الذاتية {n} من أصل {m} من المهارات المطلوبة، ويمنحها النموذج المحلي {score}/100 ({rec}).",
        "ckb": "ژیاننامەکە {n} لە {m} کارامەیی پێویست دەگرێتەوە و مۆدێلی ناوخۆیی نمرەی {score}/100 ی پێدەدات ({rec}).",
    },
    "fit_noskills": {
        "en": "The local model scores the CV {score}/100 ({rec}).",
        "ar": "يمنح النموذج المحلي السيرة الذاتية {score}/100 ({rec}).",
        "ckb": "مۆدێلی ناوخۆیی نمرەی {score}/100 بە ژیاننامەکە دەدات ({rec}).",
    },
    "flags": {
        "en": "{n} possible inconsistencies should be verified in the interview.",
        "ar": "ينبغي التحقق من {n} من التناقضات المحتملة خلال المقابلة.",
        "ckb": "پێویستە {n} ناتەبایی ئەگەری لە چاوپێکەوتندا پشتڕاست بکرێنەوە.",
    },
    "no_flags": {
        "en": "The rule checker found no inconsistencies to verify.",
        "ar": "لم يرصد المدقق الآلي أي تناقضات تحتاج إلى تحقق.",
        "ckb": "پشکنەری یاساکان هیچ ناتەباییەکی نەدۆزییەوە کە پێویستی بە پشتڕاستکردنەوە بێت.",
    },
}
# name prefixes for the summary
WHO = {
    "en": {"named": "{name} has", "anon": "The candidate has"},
    "ar": {"named": " لـ{name}", "anon": ""},
    "ckb": {"named": "{name} ", "anon": ""},
}


def lang_of(ui_lang: str | None) -> str:
    v = (ui_lang or "en").strip().lower()
    return v if v in LANGS else "en"


def _num(x: float) -> str:
    x = round(float(x), 1)
    return str(int(x)) if x == int(x) else f"{x:.1f}"


def fmt_years(y: float, lang: str) -> str:
    """'3.5 years' / '3.5 سنة' / '3.5 ساڵ' with Arabic number agreement."""
    s = _num(y)
    f = round(float(y), 1)
    if lang == "en":
        return f"{s} year" if f == 1 else f"{s} years"
    if lang == "ckb":
        return f"{s} ساڵ"
    if f != int(f):
        return f"{s} سنة"
    i = int(f)
    if i == 1:
        return "سنة واحدة"
    if i == 2:
        return "سنتين"
    if 3 <= i <= 10:
        return f"{i} سنوات"
    return f"{i} سنة"


def join(items, lang: str, limit: int = 6) -> str:
    items = [str(x) for x in items if str(x).strip()]
    more = len(items) - limit
    out = _SEP[lang].join(items[:limit])
    if more > 0:
        out += {"en": f" (+{more} more)", "ar": f" (و{more} أخرى)", "ckb": f" (+{more} ی تر)"}[lang]
    return out


def edu_label(level: str, lang: str) -> str:
    return EDU_LABELS[lang].get(level or "any", level or "")


def rec_label(rec: str, lang: str) -> str:
    return REC_LABELS[lang].get(rec, rec)


def language_label(name: str, canonical: str, lang: str) -> str:
    return LANGUAGE_LABELS[lang].get(canonical, name)


def section_label(key: str, lang: str) -> str:
    return SECTION_LABELS[lang].get(key, key)


def strength(key: str, lang: str, **kw) -> str:
    return STRENGTHS[key][lang].format(**kw)


def weakness(key: str, lang: str, **kw) -> str:
    return WEAKNESSES[key][lang].format(**kw)


def summary_part(key: str, lang: str, **kw) -> str:
    return SUMMARY[key][lang].format(**kw)


def who(name: str, lang: str) -> str:
    return WHO[lang]["named" if name else "anon"].format(name=name)
