"""Human-readable texts (English / Modern Standard Arabic / Central Kurdish Sorani) for checker Findings.

Red flags are always worded as a "possible inconsistency to verify" - neutral, never an accusation - and come with a
suggested interview question HR can ask. Templates use `format_map` with a defaulting dict, so a Finding that lacks
some params still renders.
"""
from __future__ import annotations

from ...schemas import Mistake, RedFlag
from .types import ISSUE_CODES, CheckerReport, Finding

__all__ = ["render", "to_schema", "LANGS"]

LANGS = ("en", "ar", "ckb")
_LRM = "‎"

_PREFIX = {
    "en": "Possible inconsistency to verify: ",
    "ar": "تناقض محتمل يستحق التحقق: ",
    "ckb": "ناتەباییەکی ئەگەری کە پێویستە پشتڕاست بکرێتەوە: ",
}
_PRESENT = {"en": "present", "ar": "حتى الآن", "ckb": "ئێستا"}
_SECTION = {
    "experience": {"en": "Experience", "ar": "الخبرة العملية", "ckb": "ئەزموونی کار"},
    "education": {"en": "Education", "ar": "التعليم", "ckb": "خوێندن"},
    "skills": {"en": "Skills", "ar": "المهارات", "ckb": "کارامەییەکان"},
    "languages": {"en": "Languages", "ar": "اللغات", "ckb": "زمانەکان"},
    "projects": {"en": "Projects", "ar": "المشاريع", "ckb": "پرۆژەکان"},
    "summary": {"en": "Summary", "ar": "الملخص", "ckb": "پوختە"},
    "contact": {"en": "Contact details", "ar": "معلومات الاتصال", "ckb": "زانیاریی پەیوەندی"},
    "certifications": {"en": "Certifications", "ar": "الشهادات والدورات", "ckb": "بڕوانامە و خولەکان"},
    "personal": {"en": "Personal information", "ar": "المعلومات الشخصية", "ckb": "زانیاریی کەسی"},
    "references": {"en": "References", "ar": "المراجع", "ckb": "سەرچاوەکان"},
    "header": {"en": "CV header", "ar": "رأس السيرة الذاتية", "ckb": "سەرەتای ژیاننامە"},
    "other": {"en": "CV", "ar": "السيرة الذاتية", "ckb": "ژیاننامە"},
}
_LINE = {"en": "line {n}", "ar": "السطر {n}", "ckb": "دێڕی {n}"}
_FIELD = {
    "email": {"en": "email address", "ar": "بريد إلكتروني", "ckb": "ناونیشانی ئیمەیڵ"},
    "phone": {"en": "phone number", "ar": "رقم هاتف", "ckb": "ژمارەی تەلەفۆن"},
    "email_phone": {"en": "email address or phone number", "ar": "بريد إلكتروني أو رقم هاتف",
                    "ckb": "ناونیشانی ئیمەیڵ یان ژمارەی تەلەفۆن"},
}
_FIELD_DEF_AR = {"email": "عنوان البريد الإلكتروني", "phone": "رقم الهاتف"}

# (code, variant) -> lang -> (detail template, interview question template). Variant "" is the default.
_T: dict[tuple[str, str], dict[str, tuple[str, str]]] = {
    # ------------------------------------------------------------------ mistakes
    ("spelling", ""): {
        "en": ("Possible spelling mistake: \"{word}\"{sugg}.", ""),
        "ar": ("خطأ إملائي محتمل: \"{word}\"{sugg}.", ""),
        "ckb": ("هەڵەی ڕێنووسی ئەگەری: \"{word}\"{sugg}.", ""),
    },
    ("grammar", "repeated_word"): {
        "en": ("Repeated word: \"{phrase}\".", ""),
        "ar": ("كلمة مكررة: \"{phrase}\".", ""),
        "ckb": ("وشەی دووبارەکراوە: \"{phrase}\".", ""),
    },
    ("grammar", "article"): {
        "en": ("The article a/an looks wrong in \"{phrase}\".", ""),
        "ar": ("يبدو استخدام أداة التنكير a/an غير صحيح في \"{phrase}\".", ""),
        "ckb": ("بەکارهێنانی a/an لە \"{phrase}\"دا هەڵە دیارە.", ""),
    },
    ("grammar", "agreement"): {
        "en": ("Possible grammar error (agreement or verb form) in: \"{phrase}\".", ""),
        "ar": ("خطأ نحوي محتمل (في المطابقة أو صيغة الفعل) في: \"{phrase}\".", ""),
        "ckb": ("هەڵەیەکی ڕێزمانی ئەگەری (لە گونجاندنی کار و بکەر یان شێوەی کار) لە: \"{phrase}\".", ""),
    },
    ("grammar", ""): {
        "en": ("Possible grammar issue: \"{phrase}\".", ""),
        "ar": ("خطأ نحوي محتمل: \"{phrase}\".", ""),
        "ckb": ("هەڵەی ڕێزمانی ئەگەری: \"{phrase}\".", ""),
    },
    ("formatting", "date_style"): {
        "en": ("Dates are written in different styles across the roles (for example \"{value}\").", ""),
        "ar": ("كُتبت التواريخ بأشكال مختلفة بين الوظائف (مثل \"{value}\").", ""),
        "ckb": ("بەروارەکان لە نێوان کارەکاندا بە شێوازی جیاواز نووسراون (بۆ نموونە \"{value}\").", ""),
    },
    ("formatting", "run_together"): {
        "en": ("Two sentences or bullet points run together without a space{in_phrase}.", ""),
        "ar": ("جملتان أو نقطتان متصلتان دون مسافة بينهما{in_phrase}.", ""),
        "ckb": ("دوو ڕستە یان دوو خاڵ بەبێ بۆشایی پێکەوە نووسراون{in_phrase}.", ""),
    },
    ("formatting", ""): {
        "en": ("Possible formatting issue{in_phrase}.", ""),
        "ar": ("مشكلة محتملة في التنسيق{in_phrase}.", ""),
        "ckb": ("کێشەیەکی ئەگەری لە فۆرمات و ڕێکخستنی ژیاننامەکەدا{in_phrase}.", ""),
    },
    ("missing_section", ""): {
        "en": ("The \"{section_n}\" section is missing or could not be found.", ""),
        "ar": ("قسم \"{section_n}\" غير موجود أو تعذّر العثور عليه.", ""),
        "ckb": ("بەشی \"{section_n}\" بوونی نییە یان نەدۆزرایەوە.", ""),
    },
    ("missing_contact", ""): {
        "en": ("No {field_n} was found in the CV.", ""),
        "ar": ("لم يُعثر على {field_n} في السيرة الذاتية.", ""),
        "ckb": ("{field_n} لە ژیاننامەکەدا نەدۆزرایەوە.", ""),
    },
    ("email_invalid", ""): {
        "en": ("The email address \"{value}\" does not look valid.", ""),
        "ar": ("عنوان البريد الإلكتروني \"{value}\" لا يبدو صحيحًا.", ""),
        "ckb": ("ناونیشانی ئیمەیڵی \"{value}\" دروست دیار نییە.", ""),
    },
    ("phone_invalid", ""): {
        "en": ("The phone number \"{value}\" does not look valid (expected e.g. +964 7XX XXX XXXX or 07XX XXX XXXX).",
               ""),
        "ar": ("رقم الهاتف \"{value}\" لا يبدو صحيحًا (الصيغة المتوقعة مثلًا " + _LRM + "+964 7XX XXX XXXX أو "
               + _LRM + "07XX XXX XXXX).", ""),
        "ckb": ("ژمارەی تەلەفۆنی \"{value}\" دروست دیار نییە (نموونە: " + _LRM + "+964 7XX XXX XXXX یان "
                + _LRM + "07XX XXX XXXX).", ""),
    },
    # ------------------------------------------------------------------ red flags
    ("date_overlap", ""): {
        "en": ("{P}the periods {a} and {b} overlap by about {months_c}.{part}",
               "The periods {a} and {b} overlap by about {months_c}. Could you explain how you combined these roles "
               "at the same time?"),
        "ar": ("{P}تتداخل الفترتان {a} و {b} بنحو {months_c}.{part}",
               "تتداخل الفترتان {a} و {b} بنحو {months_c}. هل يمكنك توضيح كيف جمعت بين هذين الدورين في الوقت نفسه؟"),
        "ckb": ("{P}ماوەکانی {a} و {b} نزیکەی {months_c} بەسەر یەکدا دەکەون.{part}",
                "ماوەکانی {a} و {b} نزیکەی {months_c} بەسەر یەکدا دەکەون. دەتوانیت ڕوونی بکەیتەوە چۆن لە هەمان "
                "کاتدا ئەم دوو کارەت پێکەوە دەکرد؟"),
    },
    ("timeline_gap", ""): {
        "en": ("{P}there is a gap of about {months_c} between the role ending {a} and the next role starting {b}.",
               "There seems to be a gap of about {months_c} between {a} and {b}. Could you tell us about that "
               "period?"),
        "ar": ("{P}توجد فجوة تقارب {months_c} بين انتهاء العمل في {a} وبدء العمل التالي في {b}.",
               "يبدو أن هناك فترة تقارب {months_c} بين {a} و {b}. هل يمكنك أن تحدثنا عن تلك الفترة؟"),
        "ckb": ("{P}بۆشاییەکی نزیکەی {months_c} هەیە لە نێوان کۆتایی کارێک لە {a} و دەستپێکی کاری دواتر لە {b}.",
                "وا دیارە نزیکەی {months_c} بۆشایی لە نێوان {a} و {b} هەیە. دەتوانیت باسی ئەو ماوەیەمان بۆ بکەیت؟"),
    },
    ("experience_mismatch", ""): {
        "en": ("{P}the CV mentions {claimed_y} of experience, but the dated roles add up to about {computed_y}.",
               "Your CV mentions {claimed_y} of experience, while the dated roles cover about {computed_y}. Could "
               "you walk us through the experience that is not listed with dates?"),
        "ar": ("{P}تذكر السيرة الذاتية خبرة {claimed_y}، بينما يبلغ مجموع فترات العمل المؤرخة نحو {computed_y}.",
               "تذكر سيرتك الذاتية خبرة {claimed_y}، في حين تغطي الوظائف المؤرخة نحو {computed_y}. هل يمكنك توضيح "
               "الخبرة غير المذكورة بتواريخ؟"),
        "ckb": ("{P}لە ژیاننامەکەدا {claimed_y} ئەزموون نووسراوە، بەڵام کۆی ماوەی کارە بەرواردارەکان نزیکەی "
                "{computed_y}ە.",
                "لە ژیاننامەکەتدا {claimed_y} ئەزموون نووسراوە، لە کاتێکدا کارە بەرواردارەکان نزیکەی {computed_y} "
                "دەگرنەوە. دەتوانیت ئەو ئەزموونەمان بۆ ڕوون بکەیتەوە کە بەرواری بۆ دیاری نەکراوە؟"),
    },
    ("seniority_mismatch", ""): {
        "en": ("{P}the title \"{title}\" usually requires more experience than the roughly {years_y} shown by the "
               "dated roles.",
               "In the role \"{title}\", what were your main responsibilities, and how many people or projects did "
               "you lead?"),
        "ar": ("{P}يتطلب المسمى الوظيفي \"{title}\" عادةً خبرة أطول مما تُظهره فترات العمل المؤرخة (نحو {years_y}).",
               "ما مسؤولياتك الرئيسية في دور \"{title}\"، وكم عدد الأشخاص أو المشاريع التي كنت تقودها؟"),
        "ckb": ("{P}ناونیشانی کاری \"{title}\" بە زۆری ئەزموونێکی زیاتری پێویستە لەوەی کارە بەرواردارەکان پیشانی "
                "دەدەن (نزیکەی {years_y}).",
                "لە کاری \"{title}\"دا بەرپرسیارێتییە سەرەکییەکانت چی بوون، و سەرپەرشتی چەند کەس یان پرۆژەت "
                "دەکرد؟"),
    },
    ("inflated_title", "jump"): {
        "en": ("{P}the move from \"{from_title}\" to \"{title}\" happened within about {years_y}, which is "
               "unusually fast.",
               "Could you describe the scope of the \"{title}\" role and how the move from \"{from_title}\" came "
               "about?"),
        "ar": ("{P}تم الانتقال من \"{from_title}\" إلى \"{title}\" خلال نحو {years_y}، وهي مدة قصيرة على غير "
               "المعتاد.",
               "هل يمكنك وصف نطاق دور \"{title}\" وكيف تم الانتقال إليه من \"{from_title}\"؟"),
        "ckb": ("{P}گواستنەوە لە \"{from_title}\" بۆ \"{title}\" لە ماوەی نزیکەی {years_y}دا ڕوویداوە، کە بە "
                "شێوەیەکی نائاسایی خێرایە.",
                "دەتوانیت سنووری کاری \"{title}\" و چۆنیەتی گواستنەوەت لە \"{from_title}\" باس بکەیت؟"),
    },
    ("inflated_title", "exec"): {
        "en": ("{P}\"{title}\" is an executive-level title, but the dated roles add up to only about {years_y}.",
               "Could you describe the scope of the \"{title}\" role: team size, budget and who you reported to?"),
        "ar": ("{P}\"{title}\" مسمى وظيفي بمستوى تنفيذي، بينما لا يتجاوز مجموع الوظائف المؤرخة نحو {years_y}.",
               "هل يمكنك وصف نطاق دور \"{title}\": حجم الفريق والميزانية والجهة التي كنت ترفع تقاريرك إليها؟"),
        "ckb": ("{P}\"{title}\" ناونیشانێکی ئاستی جێبەجێکارییە، بەڵام کۆی کارە بەرواردارەکان تەنها نزیکەی "
                "{years_y}ە.",
                "دەتوانیت سنووری کاری \"{title}\" باس بکەیت: قەبارەی تیم، بودجە و ڕاپۆرتت بە کێ دەدا؟"),
    },
    ("inflated_title", ""): {
        "en": ("{P}the title \"{title}\" seems high compared with the experience described.",
               "Could you describe the scope and responsibilities of the \"{title}\" role?"),
        "ar": ("{P}يبدو المسمى الوظيفي \"{title}\" مرتفعًا مقارنةً بالخبرة الموصوفة.",
               "هل يمكنك وصف نطاق دور \"{title}\" ومسؤولياته؟"),
        "ckb": ("{P}ناونیشانی \"{title}\" بەراورد بە ئەزموونی باسکراو بەرز دیارە.",
                "دەتوانیت سنوور و بەرپرسیارێتییەکانی کاری \"{title}\" باس بکەیت؟"),
    },
    ("skill_without_evidence", ""): {
        "en": ("{P}\"{skill}\" is listed as a skill but is not mentioned in any role or project.",
               "Could you give an example of a project or task where you used {skill}?"),
        "ar": ("{P}المهارة \"{skill}\" مذكورة في قائمة المهارات لكنها لا تظهر في أي وظيفة أو مشروع.",
               "هل يمكنك إعطاء مثال على مشروع أو مهمة استخدمت فيها {skill}؟"),
        "ckb": ("{P}\"{skill}\" وەک کارامەیی نووسراوە، بەڵام لە هیچ کار یان پرۆژەیەکدا باس نەکراوە.",
                "دەتوانیت نموونەی پرۆژەیەک یان ئەرکێک بهێنیتەوە کە تێیدا {skill} بەکارت هێنابێت؟"),
    },
    ("degree_dates_impossible", "end_before_start"): {
        "en": ("{P}the education entry \"{degree}\" ends ({end}) before it starts ({start}).",
               "Could you confirm the start and end dates of \"{degree}\"?"),
        "ar": ("{P}تاريخ انتهاء المؤهل \"{degree}\" ({end}) يسبق تاريخ بدايته ({start}).",
               "هل يمكنك تأكيد تاريخَي بدء \"{degree}\" وانتهائه؟"),
        "ckb": ("{P}بەرواری کۆتایی \"{degree}\" ({end}) پێش بەرواری دەستپێکەکەیەتی ({start}).",
                "دەتوانیت بەرواری دەستپێک و کۆتایی \"{degree}\" پشتڕاست بکەیتەوە؟"),
    },
    ("degree_dates_impossible", "future"): {
        "en": ("{P}the completion date {end} of \"{degree}\" is in the future but is not marked as expected.",
               "Have you already completed \"{degree}\", or is {end} the expected graduation date?"),
        "ar": ("{P}تاريخ إتمام \"{degree}\" ({end}) يقع في المستقبل ولم يُذكر أنه متوقع.",
               "هل أكملت \"{degree}\" بالفعل، أم أن {end} هو موعد التخرج المتوقع؟"),
        "ckb": ("{P}بەرواری تەواوکردنی \"{degree}\" ({end}) لە داهاتوودایە و وەک چاوەڕوانکراو دیاری نەکراوە.",
                "ئایا \"{degree}\" تەواو کردووە، یان {end} بەرواری چاوەڕوانکراوی دەرچوونە؟"),
    },
    ("degree_dates_impossible", "order"): {
        "en": ("{P}\"{degree}\" (completed {end}) is dated before \"{other_degree}\" ({other_start}).",
               "Could you clarify the order and dates of your degrees (\"{other_degree}\" and \"{degree}\")?"),
        "ar": ("{P}تاريخ \"{degree}\" ({end}) يسبق تاريخ \"{other_degree}\" ({other_start}).",
               "هل يمكنك توضيح ترتيب مؤهلاتك وتواريخها (\"{other_degree}\" و \"{degree}\")؟"),
        "ckb": ("{P}بەرواری \"{degree}\" ({end}) پێش بەرواری \"{other_degree}\" ({other_start}) دەکەوێت.",
                "دەتوانیت ڕیزبەندی و بەروارەکانی بڕوانامەکانت ڕوون بکەیتەوە (\"{other_degree}\" و \"{degree}\")؟"),
    },
    ("degree_dates_impossible", ""): {
        "en": ("{P}the dates of an education entry look impossible.",
               "Could you confirm the dates of your education?"),
        "ar": ("{P}تبدو تواريخ أحد المؤهلات الدراسية غير ممكنة.", "هل يمكنك تأكيد تواريخ مؤهلاتك الدراسية؟"),
        "ckb": ("{P}بەروارەکانی یەکێک لە بڕوانامەکان نەگونجاو دیارن.",
                "دەتوانیت بەروارەکانی خوێندنت پشتڕاست بکەیتەوە؟"),
    },
    ("contact_inconsistent", ""): {
        "en": ("{P}the CV lists more than one {field_n} ({values}).",
               "Which {field_n} should we use to contact you?"),
        "ar": ("{P}تتضمن السيرة الذاتية أكثر من {field_n} واحد ({values}).",
               "ما {field_def} الذي نستخدمه للتواصل معك؟"),
        "ckb": ("{P}لە ژیاننامەکەدا زیاتر لە یەک {field_n} نووسراوە ({values}).",
                "کام {field_n} بۆ پەیوەندیکردن بە تۆوە بەکاربهێنین؟"),
    },
    ("unrealistic_claim", "tech_years"): {
        "en": ("{P}the CV mentions {claimed_y} of {tech} experience, but {tech} has only existed for about {max_y}.",
               "When did you start working with {tech}, and on which projects?"),
        "ar": ("{P}تذكر السيرة الذاتية خبرة {claimed_y} في {tech}، بينما لم يمضِ على ظهور {tech} سوى نحو {max_y}.",
               "متى بدأت العمل باستخدام {tech}، وفي أي مشاريع؟"),
        "ckb": ("{P}لە ژیاننامەکەدا {claimed_y} ئەزموون لە {tech} نووسراوە، بەڵام {tech} تەنها نزیکەی {max_y}ە "
                "هەیە.",
                "کەی دەستت کرد بە کارکردن لەگەڵ {tech}، و لە چ پرۆژەیەکدا؟"),
    },
    ("unrealistic_claim", "dates_reversed"): {
        "en": ("{P}the role dated {start} – {end} ends before it starts.",
               "Could you confirm the start and end dates of this role?"),
        "ar": ("{P}تاريخ انتهاء الوظيفة ({end}) يسبق تاريخ بدايتها ({start}).",
               "هل يمكنك تأكيد تاريخَي بدء هذه الوظيفة وانتهائها؟"),
        "ckb": ("{P}بەرواری کۆتایی ئەم کارە ({end}) پێش بەرواری دەستپێکەکەیەتی ({start}).",
                "دەتوانیت بەرواری دەستپێک و کۆتایی ئەم کارە پشتڕاست بکەیتەوە؟"),
    },
    ("unrealistic_claim", "future_start"): {
        "en": ("{P}the role dated {start} starts in the future.", "Could you confirm the dates of this role?"),
        "ar": ("{P}تبدأ الوظيفة المؤرخة {start} في تاريخ مستقبلي.", "هل يمكنك تأكيد تواريخ هذه الوظيفة؟"),
        "ckb": ("{P}ئەم کارە بە بەرواری {start} لە داهاتوودا دەست پێدەکات.",
                "دەتوانیت بەروارەکانی ئەم کارە پشتڕاست بکەیتەوە؟"),
    },
    ("unrealistic_claim", "achievement"): {
        "en": ("{P}the achievement \"{claim}\" seems implausible for one person or for the time frame given.",
               "Could you walk us through how this result was achieved and measured, and who else was involved?"),
        "ar": ("{P}يبدو الإنجاز \"{claim}\" غير قابل للتصديق بالنسبة إلى شخص واحد أو إلى المدة المذكورة.",
               "هل يمكنك شرح كيفية تحقيق هذه النتيجة وقياسها، ومن شارك فيها أيضًا؟"),
        "ckb": ("{P}دەستکەوتی \"{claim}\" بۆ یەک کەس یان بۆ ئەو ماوەیەی باسکراوە باوەڕپێنەکراو دیارە.",
                "دەتوانیت ڕوونی بکەیتەوە ئەم ئەنجامە چۆن بەدەست هات و چۆن پێوانە کرا، و کێی تر بەشدار بوو؟"),
    },
    ("unrealistic_claim", ""): {
        "en": ("{P}a claim in the CV seems unusually high.",
               "Could you tell us more about this claim and how it can be verified?"),
        "ar": ("{P}يبدو أحد الادعاءات في السيرة الذاتية مرتفعًا على غير المعتاد.",
               "هل يمكنك إخبارنا بالمزيد عن هذا الادعاء وكيف يمكن التحقق منه؟"),
        "ckb": ("{P}یەکێک لە بانگەشەکانی ناو ژیاننامەکە بە شێوەیەکی نائاسایی بەرز دیارە.",
                "دەتوانیت زیاتر باسی ئەم بانگەشەیەمان بۆ بکەیت و چۆن دەتوانرێت پشتڕاست بکرێتەوە؟"),
    },
}
_SUGG = {"en": " (suggestion: \"{s}\")", "ar": " (الصواب على الأرجح: \"{s}\")", "ckb": " (لەوانەیە دروستەکەی \"{s}\" بێت)"}
_PART = {
    "en": " At least one of the roles looks part-time or freelance, so this may be expected.",
    "ar": " يبدو أن أحد الدورين بدوام جزئي أو عمل حر، لذا قد يكون ذلك متوقعًا.",
    "ckb": " وا دیارە یەکێک لە کارەکان نیوەکات یان سەربەخۆیە، بۆیە لەوانەیە ئاسایی بێت.",
}


class _Defaults(dict):
    def __missing__(self, key):          # unknown placeholder -> empty text, never KeyError
        return ""


def _lang(lang: str | None) -> str:
    v = (lang or "en").strip().lower()
    v = {"ku": "ckb", "kurdish": "ckb", "sorani": "ckb", "arabic": "ar", "english": "en"}.get(v, v)
    return v if v in LANGS else "en"


def _num(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x or "")
    return str(int(f)) if f == int(f) else f"{f:.1f}"


def _count(n, unit: str, lang: str) -> str:
    """'3 months' / '3 أشهر' / '3 مانگ' (Arabic number agreement handled)."""
    s = _num(n)
    try:
        f = float(n)
    except (TypeError, ValueError):
        return s
    if lang == "en":
        return f"{s} {unit}{'' if f == 1 else 's'}"
    if lang == "ckb":
        return f"{s} {'مانگ' if unit == 'month' else 'ساڵ'}"
    one, two, few, many = (("شهر واحد", "شهرين", "أشهر", "شهرًا") if unit == "month"
                           else ("سنة واحدة", "سنتين", "سنوات", "سنة"))
    if f != int(f):
        return f"{s} {'شهر' if unit == 'month' else 'سنة'}"
    i = int(f)
    if i == 1:
        return one
    if i == 2:
        return two
    if 3 <= i <= 10:
        return f"{i} {few}"
    return f"{i} {many}"


def _range(r, lang: str) -> str:
    if isinstance(r, (list, tuple)) and len(r) == 2:
        start, end = r
        return f"{start or '?'} – {end if end else _PRESENT[lang]}"
    return str(r or "")


def _location(f: Finding, lang: str) -> str:
    sec = _SECTION.get(f.location or "", None)
    name = sec[lang] if sec else (f.location or "")
    line = f.params.get("line") if isinstance(f.params, dict) else None
    if line:
        ln = _LINE[lang].format(n=line)
        return f"{name}, {ln}" if name else ln
    return name


def _values(f: Finding, lang: str) -> _Defaults:
    p = dict(f.params or {})
    v = _Defaults({k: ("" if val is None else val) for k, val in p.items()})
    v["P"] = _PREFIX[lang]
    for key in ("a", "b"):
        if isinstance(p.get(key), (list, tuple)):
            v[key] = _range(p[key], lang)
        elif key in p:
            v[key] = p[key] if p[key] else _PRESENT[lang]
    if "end" in p:
        v["end"] = p["end"] if p["end"] else _PRESENT[lang]
    if "months" in p:
        v["months_c"] = _count(p["months"], "month", lang)
    for key in ("claimed", "computed", "years", "required", "max_years"):
        if key in p:
            v[f"{key}_y"] = _count(p[key], "year", lang)
    if "max_years" in p:
        v["max_y"] = v["max_years_y"]
    v["part"] = _PART[lang] if p.get("part_time") else ""
    sugg = p.get("suggestion")
    v["sugg"] = _SUGG[lang].format(s=sugg) if sugg else ""
    sec = _SECTION.get(str(p.get("section", "")))
    v["section_n"] = sec[lang] if sec else str(p.get("section", ""))
    fld = _FIELD.get(str(p.get("field", "")))
    v["field_n"] = fld[lang] if fld else str(p.get("field", ""))
    v["field_def"] = _FIELD_DEF_AR.get(str(p.get("field", "")), v["field_n"])
    vals = p.get("values")
    if isinstance(vals, (list, tuple)):
        v["values"] = ", ".join(str(x) for x in vals)
    phrase = p.get("phrase")
    v["in_phrase"] = f": \"{phrase}\"" if phrase else ""
    return v


def _templates(f: Finding) -> dict[str, tuple[str, str]]:
    variant = str((f.params or {}).get("variant", "") or "")
    if f.code == "inflated_title" and not variant and (f.params or {}).get("from_title"):
        variant = "jump"
    return _T.get((f.code, variant)) or _T.get((f.code, "")) or _T[("unrealistic_claim", "")]


def render(finding: Finding, lang: str) -> dict:
    """Finding -> dict with localized texts:
    {"code", "kind", "type", "category", "detail", "location_in_cv", "evidence_quote", "severity",
     "suggested_interview_question"} (question empty for mistakes)."""
    lang = _lang(lang)
    kind, category = ISSUE_CODES.get(finding.code, ("red_flag", "inconsistent_info"))
    detail_t, question_t = _templates(finding)[lang]
    vals = _values(finding, lang)
    detail = " ".join(detail_t.format_map(vals).split())
    question = " ".join(question_t.format_map(vals).split()) if kind == "red_flag" else ""
    return {
        "code": finding.code,
        "kind": kind,
        "type": category,
        "category": category,
        "detail": detail,
        "location_in_cv": _location(finding, lang),
        "evidence_quote": finding.evidence_quote,
        "severity": finding.severity,
        "suggested_interview_question": question,
    }


def to_schema(report: CheckerReport, lang: str) -> tuple[list[Mistake], list[RedFlag]]:
    """Render all findings of a report into schema objects (red flags without evidence are dropped)."""
    mistakes: list[Mistake] = []
    flags: list[RedFlag] = []
    for f in report.findings:
        if f.code not in ISSUE_CODES:
            continue
        d = render(f, lang)
        if d["kind"] == "mistake":
            mistakes.append(Mistake(type=d["category"], detail=d["detail"], location_in_cv=d["location_in_cv"]))
        elif d["evidence_quote"].strip():
            flags.append(RedFlag(category=d["category"], detail=d["detail"], evidence_quote=d["evidence_quote"],
                                 severity=d["severity"], suggested_interview_question=d["suggested_interview_question"]))
    return mistakes, flags
