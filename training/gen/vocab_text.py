"""Language resources for CV / job-description text: names, places, organisations, headings, months, templates.

All person names are fake: English and Arabic names come from Faker pools (see names.py); the Kurdish Sorani lists
below are common given / family names (invented combinations, no real person). Organisation names are composed
randomly from neutral words; universities and cities are public place / institution names used as vocabulary.
"""
from __future__ import annotations

# --------------------------------------------------------------------------------------------- Kurdish names
# (Sorani script, ASCII transliteration used for e-mail handles)
CKB_MALE = [
    ("ئارام", "aram"), ("هێمن", "hemin"), ("دیلان", "dilan"), ("کاروان", "karwan"), ("هاوڕێ", "hawre"),
    ("ئاسۆ", "aso"), ("بەختیار", "bakhtiyar"), ("دانا", "dana"), ("ڕێبوار", "rebwar"), ("شاخەوان", "shakhawan"),
    ("سەردار", "sardar"), ("ئازاد", "azad"), ("هەڵگورد", "halgurd"), ("کامەران", "kamaran"), ("ڕزگار", "rizgar"),
    ("سیروان", "sirwan"), ("زانا", "zana"), ("ئاکۆ", "ako"), ("گۆران", "goran"), ("هیوا", "hiwa"),
    ("شوان", "shwan"), ("دڵشاد", "dilshad"), ("نەوزاد", "nawzad"), ("پشتیوان", "pshtiwan"), ("ڕەنج", "ranj"),
    ("سامان", "saman"), ("سۆران", "soran"), ("یاسین", "yasin"), ("کۆسار", "kosar"), ("بەهرۆز", "bahroz"),
    ("ئومێد", "omed"), ("فەرهاد", "farhad"), ("هاوژین", "hawzhin"), ("لاوین", "lawin"), ("ڕێکەوت", "rekawt"),
]
CKB_FEMALE = [
    ("شیلان", "shilan"), ("ڕێژین", "rezhin"), ("ئاڤان", "avan"), ("سۆز", "soz"), ("بەفرین", "bafrin"),
    ("ڤیان", "vian"), ("ژیلا", "zhila"), ("هێرۆ", "hero"), ("نیان", "nian"), ("ڕووناک", "runak"),
    ("شنۆ", "shno"), ("دیمەن", "diman"), ("ئەڤین", "avin"), ("گەلاوێژ", "gelawezh"), ("چنار", "chinar"),
    ("بێریڤان", "berivan"), ("ڕۆژان", "rozhan"), ("سارا", "sara"), ("کەژاڵ", "kazhal"), ("تارا", "tara"),
    ("نازدار", "nazdar"), ("هانا", "hana"), ("لاڤین", "lavin"), ("پەیام", "payam"), ("دڵنیا", "dlnya"),
    ("ئاوات", "awat"), ("شادی", "shadi"), ("هەتاو", "hatau"), ("بەیان", "bayan"), ("نەسرین", "nasrin"),
]
CKB_FAMILY = [
    ("ئەحمەد", "ahmed"), ("محەمەد", "mohammed"), ("کەریم", "karim"), ("عەزیز", "aziz"), ("ڕەسوڵ", "rasul"),
    ("قادر", "qadir"), ("حەسەن", "hasan"), ("عومەر", "omar"), ("عەبدوڵڵا", "abdulla"), ("مستەفا", "mustafa"),
    ("سەعید", "saeed"), ("ئیبراهیم", "ibrahim"), ("جەلال", "jalal"), ("ساڵح", "salih"), ("حەمە", "hama"),
    ("ئەمین", "amin"), ("فەتاح", "fatah"), ("خالید", "khalid"), ("نووری", "nuri"), ("عەلی", "ali"),
    ("ڕەشید", "rashid"), ("مەحموود", "mahmood"), ("تۆفیق", "tofiq"), ("جەمیل", "jamil"), ("شەریف", "sharif"),
    ("حوسێن", "hussein"), ("یوسف", "yousif"), ("سلێمان", "sulaiman"), ("حەمید", "hamid"), ("ڕەحیم", "rahim"),
]

# --------------------------------------------------------------------------------------------- places
# (en, ar, ckb, country_key)
CITIES = [
    ("Erbil", "أربيل", "هەولێر", "krg"), ("Sulaymaniyah", "السليمانية", "سلێمانی", "krg"),
    ("Duhok", "دهوك", "دهۆک", "krg"), ("Halabja", "حلبجة", "هەڵەبجە", "krg"), ("Zakho", "زاخو", "زاخۆ", "krg"),
    ("Ranya", "رانية", "ڕانیە", "krg"), ("Koya", "كويه", "کۆیە", "krg"), ("Soran", "سوران", "سۆران", "krg"),
    ("Akre", "عقرة", "ئاکرێ", "krg"), ("Chamchamal", "جمجمال", "چەمچەماڵ", "krg"),
    ("Baghdad", "بغداد", "بەغدا", "iq"), ("Kirkuk", "كركوك", "کەرکووک", "iq"), ("Basra", "البصرة", "بەسرە", "iq"),
    ("Mosul", "الموصل", "مووسڵ", "iq"), ("Najaf", "النجف", "نەجەف", "iq"), ("Karbala", "كربلاء", "کەربەلا", "iq"),
    ("Amman", "عمّان", "عەممان", "jo"), ("Istanbul", "إسطنبول", "ئیستانبوڵ", "tr"), ("Dubai", "دبي", "دوبەی", "ae"),
    ("Beirut", "بيروت", "بەیروت", "lb"), ("London", "لندن", "لەندەن", "uk"), ("Berlin", "برلين", "بەرلین", "de"),
]
CITY_WEIGHTS = [10, 9, 6, 2, 2, 1.5, 1.5, 1.2, 1, 1, 7, 4, 3, 3, 1.5, 1.5, 1, 1, 1, 0.6, 0.6, 0.6]
COUNTRIES = {
    "krg": ("Kurdistan Region, Iraq", "إقليم كوردستان، العراق", "هەرێمی کوردستان، عێراق"),
    "iq": ("Iraq", "العراق", "عێراق"), "jo": ("Jordan", "الأردن", "ئوردن"), "tr": ("Turkey", "تركيا", "تورکیا"),
    "ae": ("UAE", "الإمارات", "ئیمارات"), "lb": ("Lebanon", "لبنان", "لوبنان"), "uk": ("United Kingdom", "المملكة المتحدة", "بەریتانیا"),
    "de": ("Germany", "ألمانيا", "ئەڵمانیا"),
}

UNIVERSITIES = [
    ("University of Sulaimani", "جامعة السليمانية", "زانکۆی سلێمانی"),
    ("Salahaddin University-Erbil", "جامعة صلاح الدين - أربيل", "زانکۆی سەلاحەدین - هەولێر"),
    ("University of Duhok", "جامعة دهوك", "زانکۆی دهۆک"),
    ("Koya University", "جامعة كويه", "زانکۆی کۆیە"),
    ("University of Baghdad", "جامعة بغداد", "زانکۆی بەغدا"),
    ("University of Mosul", "جامعة الموصل", "زانکۆی مووسڵ"),
    ("University of Basrah", "جامعة البصرة", "زانکۆی بەسرە"),
    ("Al-Mustansiriyah University", "الجامعة المستنصرية", "زانکۆی موستەنسیرییە"),
    ("University of Kirkuk", "جامعة كركوك", "زانکۆی کەرکووک"),
    ("Erbil Polytechnic University", "جامعة أربيل التقنية", "زانکۆی پۆلیتەکنیکی هەولێر"),
    ("Sulaimani Polytechnic University", "جامعة السليمانية التقنية", "زانکۆی پۆلیتەکنیکی سلێمانی"),
    ("University of Halabja", "جامعة حلبجة", "زانکۆی هەڵەبجە"),
    ("University of Raparin", "جامعة رابرين", "زانکۆی ڕاپەڕین"),
    ("University of Technology - Baghdad", "الجامعة التكنولوجية - بغداد", "زانکۆی تەکنەلۆجی - بەغدا"),
    ("University of Jordan", "الجامعة الأردنية", "زانکۆی ئوردن"),
    ("Istanbul University", "جامعة إسطنبول", "زانکۆی ئیستانبوڵ"),
]
INSTITUTES = [
    ("Erbil Technical Institute", "المعهد التقني في أربيل", "پەیمانگای تەکنیکی هەولێر"),
    ("Sulaimani Technical Institute", "المعهد التقني في السليمانية", "پەیمانگای تەکنیکی سلێمانی"),
    ("Duhok Technical Institute", "المعهد التقني في دهوك", "پەیمانگای تەکنیکی دهۆک"),
    ("Baghdad Technical Institute", "المعهد التقني في بغداد", "پەیمانگای تەکنیکی بەغدا"),
    ("Kirkuk Technical Institute", "المعهد التقني في كركوك", "پەیمانگای تەکنیکی کەرکووک"),
]
HIGH_SCHOOLS = [
    ("Azadi Preparatory School", "إعدادية آزادي", "ئامادەیی ئازادی"),
    ("Nawroz High School", "إعدادية نوروز", "ئامادەیی نەورۆز"),
    ("Al-Rafidain Preparatory School", "إعدادية الرافدين", "ئامادەیی ڕافیدەین"),
    ("Zanko Preparatory School", "إعدادية زانكو", "ئامادەیی زانکۆ"),
    ("Shahid Preparatory School", "إعدادية الشهيد", "ئامادەیی شەهید"),
]

# Brand-like words for composed organisation names (en, ar, ckb)
ORG_WORDS = [
    ("Zagros", "زاغروس", "زاگرۆس"), ("Nawroz", "نوروز", "نەورۆز"), ("Dijla", "دجلة", "دیجلە"), ("Ashti", "آشتي", "ئاشتی"),
    ("Sardam", "سردم", "سەردەم"), ("Roj", "روج", "ڕۆژ"), ("Kani", "كاني", "کانی"), ("Azmar", "أزمر", "ئەزمەڕ"),
    ("Goizha", "كويجة", "گۆیژە"), ("Safin", "سفين", "سەفین"), ("Bahar", "بهار", "بەهار"), ("Darin", "دارين", "دارین"),
    ("Hiwa", "هيوا", "هیوا"), ("Sipan", "سيبان", "سیپان"), ("Ararat", "أرارات", "ئارارات"), ("Nishtiman", "نيشتمان", "نیشتمان"),
    ("Lalav", "لالاف", "لالاڤ"), ("Bawan", "باوان", "باوان"), ("Furat", "الفرات", "فورات"), ("Noor", "النور", "نوور"),
    ("Babil", "بابل", "بابل"), ("Shams", "الشمس", "شەمس"), ("Rawanduz", "رواندوز", "ڕەواندز"), ("Hawar", "هاوار", "هاوار"),
    ("Mazi", "مازي", "مازی"), ("Chiya", "جيا", "چیا"), ("Avesta", "أفستا", "ئاڤێستا"), ("Lana", "لانا", "لانا"),
]
# organisation kind -> list of (en, ar, ckb) patterns with {x}
ORG_PATTERNS = {
    "tech": [("{x} Tech Solutions", "شركة {x} للحلول التقنية", "کۆمپانیای {x} بۆ چارەسەری تەکنیکی"),
             ("{x} Software House", "شركة {x} للبرمجيات", "کۆمپانیای {x} بۆ نەرمەکاڵا")],
    "telecom": [("{x} Telecom", "شركة {x} للاتصالات", "کۆمپانیای {x} بۆ پەیوەندییەکان"),
                ("{x} Net Services", "شركة {x} لخدمات الإنترنت", "کۆمپانیای {x} بۆ خزمەتگوزاری ئینتەرنێت")],
    "bank": [("{x} Investment Bank", "مصرف {x} للاستثمار", "بانکی {x} بۆ وەبەرهێنان"),
             ("{x} Commercial Bank", "مصرف {x} التجاري", "بانکی بازرگانی {x}")],
    "ngo": [("{x} Relief Organization", "منظمة {x} للإغاثة", "ڕێکخراوی {x} بۆ هاوکاری"),
            ("{x} Development Foundation", "مؤسسة {x} للتنمية", "دەزگای {x} بۆ گەشەپێدان")],
    "trading": [("{x} Trading Co.", "شركة {x} للتجارة العامة", "کۆمپانیای {x} بۆ بازرگانی گشتی"),
                ("{x} Group", "مجموعة {x} التجارية", "گرووپی بازرگانی {x}")],
    "construction": [("{x} Construction Co.", "شركة {x} للمقاولات", "کۆمپانیای {x} بۆ بیناسازی"),
                     ("{x} Engineering Group", "مجموعة {x} الهندسية", "گرووپی ئەندازیاری {x}")],
    "factory": [("{x} Cement Factory", "معمل {x} للإسمنت", "کارگەی چیمەنتۆی {x}"),
                ("{x} Food Industries", "شركة {x} للصناعات الغذائية", "کۆمپانیای {x} بۆ پیشەسازی خۆراک")],
    "hospital": [("{x} General Hospital", "مستشفى {x} العام", "نەخۆشخانەی گشتی {x}"),
                 ("{x} Private Hospital", "مستشفى {x} الأهلي", "نەخۆشخانەی تایبەتی {x}")],
    "school": [("{x} International School", "مدرسة {x} الدولية", "قوتابخانەی نێودەوڵەتی {x}"),
               ("{x} Secondary School", "ثانوية {x}", "قوتابخانەی ناوەندی {x}")],
    "hotel": [("{x} Grand Hotel", "فندق {x} الكبير", "هوتێلی {x}"),
              ("{x} Restaurant", "مطعم {x}", "چێشتخانەی {x}")],
    "pharmacy": [("{x} Pharmacy", "صيدلية {x}", "دەرمانخانەی {x}"),
                 ("{x} Pharmaceuticals", "شركة {x} للأدوية", "کۆمپانیای {x} بۆ دەرمان")],
    "logistics": [("{x} Logistics", "شركة {x} للخدمات اللوجستية", "کۆمپانیای {x} بۆ لۆجستیک"),
                  ("{x} Transport Co.", "شركة {x} للنقل", "کۆمپانیای {x} بۆ گواستنەوە")],
    "law_firm": [("{x} Legal Consultancy", "مكتب {x} للاستشارات القانونية", "ئۆفیسی {x} بۆ ڕاوێژکاری یاسایی"),
                 ("{x} Law Office", "مكتب {x} للمحاماة", "نووسینگەی پارێزەری {x}")],
    "agency": [("{x} Media Agency", "وكالة {x} للإعلان", "ئاژانسی ڕیکلامی {x}"),
               ("{x} Creative Studio", "استوديو {x} للتصميم", "ستۆدیۆی {x} بۆ دیزاین")],
}

# --------------------------------------------------------------------------------------------- languages
LANG_NAMES = {
    "English": ("English", "الإنجليزية", "ئینگلیزی"),
    "Arabic": ("Arabic", "العربية", "عەرەبی"),
    "Kurdish": ("Kurdish (Sorani)", "الكردية", "کوردی"),
    "Turkish": ("Turkish", "التركية", "تورکی"),
    "Persian": ("Persian", "الفارسية", "فارسی"),
    "French": ("French", "الفرنسية", "فەڕەنسی"),
    "German": ("German", "الألمانية", "ئەڵمانی"),
}
# proficiency level -> credit used by the label formula
PROF_CREDIT = {"native": 1.0, "fluent": 1.0, "advanced": 1.0, "working": 0.8, "conversational": 0.6, "basic": 0.3}
PROF_WORDS = {
    "native": (("Native", "Mother tongue"), ("اللغة الأم",), ("زمانی دایک",)),
    "fluent": (("Fluent",), ("بطلاقة",), ("بە ڕەوانی",)),
    "advanced": (("Advanced",), ("مستوى متقدم",), ("ئاستی پێشکەوتوو",)),
    "working": (("Professional working proficiency", "Upper-intermediate"), ("مستوى عمل احترافي",), ("ئاستی کاری پیشەیی",)),
    "conversational": (("Intermediate", "Conversational"), ("مستوى محادثة",), ("ئاستی گفتوگۆ",)),
    "basic": (("Basic", "Elementary"), ("مستوى مبتدئ", "أساسي"), ("سەرەتایی",)),
}
PROF_CEFR = {"native": None, "fluent": "C2", "advanced": "C1", "working": "B2", "conversational": "B1", "basic": "A2"}

# --------------------------------------------------------------------------------------------- headings & labels
HEADINGS = {
    "en": {"summary": ["Summary", "Professional Summary", "Career Summary"],
           "experience": ["Experience", "Work Experience", "Professional Experience"],
           "education": ["Education", "Education and Qualifications", "Education & Training"],
           "skills": ["Skills", "Key Skills", "Technical Skills", "Skills & Competencies"],
           "languages": ["Languages", "Language Skills"],
           "projects": ["Projects", "Selected Projects", "Key Projects"],
           "certs": ["Certificates", "Certifications", "Courses & Certificates"],
           "personal": ["Personal Information", "Personal Details"]},
    "ar": {"summary": ["الملخص", "الملخص المهني"],
           "experience": ["الخبرات العملية", "الخبرة العملية", "الخبرات العملية والمهنية"],
           "education": ["التعليم", "التعليم والمؤهلات"],
           "skills": ["المهارات", "المهارات الفنية", "المهارات والكفاءات"],
           "languages": ["اللغات"],
           "projects": ["المشاريع", "أبرز المشاريع"],
           "certs": ["الشهادات والدورات", "الدورات التدريبية"],
           "personal": ["المعلومات الشخصية", "البيانات الشخصية"]},
    "ckb": {"summary": ["پوختە", "پوختەی پیشەیی"],
            "experience": ["ئەزموونی کار", "ئەزموونی پیشەیی"],
            "education": ["خوێندن", "خوێندن و بڕوانامەکان"],
            "skills": ["کارامەییەکان", "کارامەییە سەرەکییەکان"],
            "languages": ["زمانەکان"],
            "projects": ["پرۆژەکان"],
            "certs": ["خول و بڕوانامە پیشەییەکان", "خولە ڕاهێنانییەکان"],
            "personal": ["زانیاریی کەسی"]},
}
CONTACT_LABELS = {
    "en": {"email": ["Email", "E-mail", "Mail"], "phone": ["Phone", "Mobile", "Tel"], "address": ["Address", "Location"]},
    "ar": {"email": ["البريد الإلكتروني", "الإيميل"], "phone": ["الهاتف", "رقم الهاتف", "الموبايل"], "address": ["العنوان", "السكن"]},
    "ckb": {"email": ["ئیمەیڵ", "پۆستی ئەلیکترۆنی"], "phone": ["مۆبایل", "ژمارەی تەلەفۆن"], "address": ["ناونیشان", "شوێنی نیشتەجێبوون"]},
}
SKILL_GROUP_LABELS = {"en": ("Technical", "Soft skills"), "ar": ("مهارات تقنية", "مهارات شخصية"),
                      "ckb": ("کارامەیی تەکنیکی", "کارامەیی کەسی")}
PAGE_FOOTER = {"en": "Page {a} of {b}", "ar": "صفحة {a} من {b}", "ckb": "لاپەڕە {a} لە {b}"}

# Protected attribute lines (only drawn from the identity RNG stream, never used by the label formula)
PROTECTED_LABELS = {
    "en": {"dob": "Date of Birth", "marital": "Marital Status", "nationality": "Nationality", "gender": "Gender"},
    "ar": {"dob": "تاريخ الميلاد", "marital": "الحالة الاجتماعية", "nationality": "الجنسية", "gender": "الجنس"},
    "ckb": {"dob": "بەرواری لەدایکبوون", "marital": "باری خێزانی", "nationality": "ڕەگەزنامە", "gender": "ڕەگەز"},
}
MARITAL_WORDS = {  # (male, female)
    "en": {"single": ("Single", "Single"), "married": ("Married", "Married")},
    "ar": {"single": ("أعزب", "عزباء"), "married": ("متزوج", "متزوجة")},
    "ckb": {"single": ("سەڵت", "سەڵت"), "married": ("خێزاندار", "خێزاندار")},
}
NATIONALITY_WORDS = {
    "iraqi": {"en": ("Iraqi", "Iraqi"), "ar": ("عراقي", "عراقية"), "ckb": ("عێراقی", "عێراقی")},
    "syrian": {"en": ("Syrian", "Syrian"), "ar": ("سوري", "سورية"), "ckb": ("سووری", "سووری")},
    "turkish": {"en": ("Turkish", "Turkish"), "ar": ("تركي", "تركية"), "ckb": ("تورک", "تورک")},
}
GENDER_WORDS = {"en": ("Male", "Female"), "ar": ("ذكر", "أنثى"), "ckb": ("نێر", "مێ")}

# --------------------------------------------------------------------------------------------- dates
MONTHS_EN_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_EN_LONG = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                  "October", "November", "December"]
MONTHS_AR_LEVANT = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
                    "تشرين الأول", "تشرين الثاني", "كانون الأول"]
MONTHS_AR_EG = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
                "نوفمبر", "ديسمبر"]
MONTHS_CKB = ["کانوونی دووەم", "شوبات", "ئازار", "نیسان", "ئایار", "حوزەیران", "تەمموز", "ئاب", "ئەیلوول",
              "تشرینی یەکەم", "تشرینی دووەم", "کانوونی یەکەم"]
PRESENT_WORDS = {"en": ["Present", "Current", "Now"], "ar": ["حتى الآن", "الآن", "حاليا"], "ckb": ["ئێستا", "هەتا ئێستا"]}
DIGITS_AR = "٠١٢٣٤٥٦٧٨٩"   # Arabic-Indic U+0660..U+0669
DIGITS_FA = "۰۱۲۳۴۵۶۷۸۹"   # Extended Arabic-Indic (Persian/Kurdish) U+06F0..U+06F9

# --------------------------------------------------------------------------------------------- bullet templates
# {V} verb / verbal noun, {obj} object, {s1},{s2} skills, {m} metric, {mn} negative metric, {p} percent,
# {n} people count, {dept} department. "tool" templates are only used with Latin tool skills.
VERBS = {
    "en": ["Prepared", "Managed", "Coordinated", "Handled", "Reviewed", "Organized", "Supported", "Delivered"],
    "ar": ["إعداد", "إدارة", "متابعة", "تنسيق", "مراجعة", "تنظيم", "تنفيذ", "دعم"],
    "ckb": ["ئامادەکردنی", "بەڕێوەبردنی", "بەدواداچوونی", "هەماهەنگیکردنی", "پێداچوونەوەی", "ڕێکخستنی",
            "جێبەجێکردنی", "پشتگیریکردنی"],
}
JD_VERBS_EN = ["Prepare", "Manage", "Coordinate", "Handle", "Review", "Organize", "Support", "Deliver"]
METRICS = {
    "en": ["efficiency", "customer satisfaction", "accuracy", "productivity", "service quality", "on-time delivery"],
    "ar": ["الكفاءة", "رضا العملاء", "الدقة", "الإنتاجية", "جودة الخدمة", "نسبة التسليم في الموعد"],
    "ckb": ["کارایی", "ڕەزامەندی کڕیاران", "دروستی", "بەرهەمهێنان", "کوالیتی خزمەتگوزاری", "گەیاندن لە کاتی خۆیدا"],
}
NEG_METRICS = {
    "en": ["errors", "costs", "delays", "processing time", "complaints", "waste"],
    "ar": ["الأخطاء", "التكاليف", "التأخير", "وقت المعالجة", "الشكاوى", "الهدر"],
    "ckb": ["هەڵەکان", "تێچوون", "دواکەوتن", "کاتی جێبەجێکردن", "سکاڵاکان", "بەفیڕۆدان"],
}
BULLETS_TOOL = {
    "en": ["{V} {obj} using {s1}.", "Used {s1} daily to support {obj}."],
    "ar": ["{V} {obj} باستخدام {s1}.", "استخدام {s1} بشكل يومي في {obj}."],
    "ckb": ["{V} {obj} بە بەکارهێنانی {s1}.", "بەکارهێنانی ڕۆژانەی {s1} بۆ {obj}."],
}
BULLETS_ONE = {
    "en": ["{V} {obj} with a focus on {s1}.", "Trained {n} new team members in {s1}.",
           "Cut {mn} by {p}% by applying {s1} to {obj}.", "Worked in a team of {n} on {obj}, responsible for {s1}."],
    "ar": ["{V} {obj} مع التركيز على {s1}.", "تدريب {n} من أعضاء الفريق الجدد على {s1}.",
           "خفض {mn} بنسبة {p}% من خلال تطبيق {s1} في {obj}.", "العمل ضمن فريق من {n} أشخاص على {obj} مع مسؤولية {s1}."],
    "ckb": ["{V} {obj} بە گرنگیدان بە {s1}.", "ڕاهێنانی {n} ئەندامی نوێی تیم لەسەر {s1}.",
            "کەمکردنەوەی {mn} بە ڕێژەی {p}% بە جێبەجێکردنی {s1}.", "کارکردن لە تیمێکی {n} کەسیدا لەسەر {obj} و بەرپرسیاربوون لە {s1}."],
}
BULLETS_TWO = {
    "en": ["{V} {obj}, drawing on {s1} and {s2}; improved {m} by {p}%.", "{V} {obj}; key areas: {s1}, {s2}."],
    "ar": ["{V} {obj} بالاعتماد على {s1}، {s2}، مما أدى إلى رفع {m} بنسبة {p}%.", "{V} {obj}؛ مجالات التركيز: {s1}، {s2}."],
    "ckb": ["{V} {obj} بە پشتبەستن بە {s1} و {s2}، کە بووە هۆی بەرزکردنەوەی {m} بە ڕێژەی {p}%.",
            "{V} {obj}؛ بوارە سەرەکییەکان: {s1}، {s2}."],
}
BULLETS_SOFT = {
    "en": ["Demonstrated strong {s1} while working on {obj}.", "Relied on {s1} to support colleagues during busy periods.",
           "Known within a team of {n} people for {s1}."],
    "ar": ["إظهار قدرة عالية في {s1} أثناء العمل على {obj}.", "الاعتماد على {s1} في دعم الزملاء خلال فترات ضغط العمل.",
           "تعزيز {s1} داخل فريق مكون من {n} أشخاص."],
    "ckb": ["نیشاندانی توانای {s1} لە کاتی کارکردن لەسەر {obj}.", "پشتبەستن بە {s1} بۆ هاوکاریکردنی هاوکاران لە کاتە قەرەباڵغەکاندا.",
            "بەهێزکردنی {s1} لەناو تیمێکی {n} کەسیدا."],
}
BULLETS_GENERIC = {
    "en": ["{V} {obj} for the {dept} department.", "Supported daily operations of the {dept} team.",
           "{V} {obj} and kept records up to date."],
    "ar": ["{V} {obj} لصالح قسم {dept}.", "دعم العمليات اليومية لفريق {dept}.", "{V} {obj} وتحديث السجلات بشكل مستمر."],
    "ckb": ["{V} {obj} بۆ بەشی {dept}.", "پشتگیریکردنی کارە ڕۆژانەکانی تیمی {dept}.", "{V} {obj} و نوێکردنەوەی تۆمارەکان بە بەردەوامی."],
}

# --------------------------------------------------------------------------------------------- summary
SUMMARY_CLAIM = {  # contains {claim}
    "en": ["{title} with {claim} in {field}. Skilled in {skills}.",
           "I am {title_a} with {claim}. My core strengths are {skills}."],
    "ar": ["{title}، لدي {claim} في مجال {field}. أتقن {skills}.",
           "أعمل في وظيفة {title} ولدي {claim}، وأبرز مهاراتي: {skills}."],
    "ckb": ["{title} بە {claim} لە بواری {field}. شارەزام لە {skills}.",
            "من {title}م و {claim}م هەیە. گرنگترین تواناکانم: {skills}."],
}
SUMMARY_PLAIN = {
    "en": ["Results-driven {title_l} with hands-on experience in {field}. Strong background in {skills}.",
           "Motivated professional seeking a role in {field}. Experienced with {skills}."],
    "ar": ["أسعى للعمل في مجال {field} حيث أمتلك خبرة عملية في {skills}.",
           "{title}، أمتلك خلفية قوية في مجال {field}، خاصة في {skills}."],
    "ckb": ["بە دوای هەلی کار دەگەڕێم لە بواری {field}، ئەزموونی کرداریم هەیە لە {skills}.",
            "{title} خاوەن پاشخانێکی بەهێز لە بواری {field}، بەتایبەتی لە {skills}."],
}
SUMMARY_CLOSING = {
    "en": ["Committed to high-quality work and continuous learning.", "Looking for a challenging position in a growing organization.",
           "Reliable, organized and eager to contribute to the team."],
    "ar": ["أحرص على الجودة والتعلم المستمر.", "أتطلع إلى فرصة عمل في مؤسسة متطورة.", "أتمتع بالدقة والالتزام بالمواعيد."],
    "ckb": ["پابەندم بە کوالیتی و فێربوونی بەردەوام.", "بە دوای پێگەیەکی پڕ لە ئاستەنگ دەگەڕێم لە دامەزراوەیەکی گەشەسەندوودا.",
            "کەسێکی ڕێکخراو و بەرپرسیارم."],
}

# --------------------------------------------------------------------------------------------- projects / certs
PROJECT_NAMES = [
    ("Process Improvement Initiative", "مبادرة تحسين العمليات", "دەستپێشخەری پەرەپێدانی پرۆسەکان"),
    ("Digital Transformation Project", "مشروع التحول الرقمي", "پرۆژەی گۆڕانکاری دیجیتاڵی"),
    ("Cost Reduction Program", "برنامج خفض التكاليف", "بەرنامەی کەمکردنەوەی خەرجی"),
    ("Community Outreach Program", "برنامج التواصل المجتمعي", "بەرنامەی گەیشتن بە کۆمەڵگا"),
    ("Quality Assurance Project", "مشروع ضمان الجودة", "پرۆژەی دڵنیایی کوالیتی"),
    ("Staff Training Program", "برنامج تدريب الموظفين", "بەرنامەی ڕاهێنانی کارمەندان"),
    ("Graduation Project", "مشروع التخرج", "پرۆژەی دەرچوون"),
    ("Volunteer Initiative", "مبادرة تطوعية", "دەستپێشخەرییەکی خۆبەخشانە"),
]
PROJECT_LINE = {"en": "{name} ({year}): {V} {obj} with a focus on {s1}.",
                "ar": "{name} ({year}): {V} {obj} مع التركيز على {s1}.",
                "ckb": "{name} ({year}): {V} {obj} بە گرنگیدان بە {s1}."}
GENERIC_CERTS = [
    ("English Language Course (IELTS 6.5)", "دورة اللغة الإنجليزية (IELTS 6.5)", "خولی زمانی ئینگلیزی (IELTS 6.5)"),
    ("Workplace Health and Safety", "الصحة والسلامة في بيئة العمل", "تەندروستی و سەلامەتی شوێنی کار"),
    ("Computer Skills Certificate (ICDL)", "شهادة مهارات الحاسوب (ICDL)", "بڕوانامەی شارەزایی کۆمپیوتەر (ICDL)"),
]

# --------------------------------------------------------------------------------------------- injected problems
GRAMMAR_ERRORS = {
    "en": ["I has worked with many clients from different sectors.",
           "Responsible of prepare the monthly reports for the management.",
           "I am work well under pressure and always meet the deadlines.",
           "Me and my colleagues was finished the project before the deadline.",
           "I am interesting in learning new methods and tools.",
           "Our department have achieved all of its targets last year.",
           "The tasks was completed on time and with high accuracy."],
    "ar": ["المهندسون في القسم يعمل على المشاريع الكبيرة.",
           "قمت بإنجاز المهام المطلوب في الوقت المحدد.",
           "الفريق الذي أعمل معهم حقق أهدافه بنجاح.",
           "ساعدت الزملاء في حل المشاكل التي تواجههم بشكل يومية.",
           "كانت التقارير التي أعددتها دقيق ومنظم.",
           "هذه الإنجازات تم تحقيقهم بفضل الالتزام."],
    "ckb": ["من ڕۆژانە ڕاپۆرت ئامادە دەکات.",
            "ئێمە پرۆژەکەمان لە کاتی خۆیدا تەواو کرد و زۆر سەرکەوتوو بووم.",
            "من لەگەڵ هاوکارەکانم کار دەکەن بۆ گەیشتن بە ئامانجەکان.",
            "ئەو ڕاپۆرتانەی ئامادەم کردبوو زۆر گرنگ بوو.",
            "تیمەکەمان هەموو ئامانجەکانی بەدەست هێنام.",
            "ئەوان هەمیشە یارمەتی کڕیاران دەدەم."],
}
UNREALISTIC_CLAIMS = {
    "en": ["Increased company revenue by 900% in three months.",
           "Single-handedly managed a team of 250 employees.",
           "Handled more than 3,000 customer requests per day on my own.",
           "Completed 75 major projects within a few months.",
           "Reduced operating costs by 95% within the first month."],
    "ar": ["زيادة إيرادات الشركة بنسبة 900% خلال ثلاثة أشهر.",
           "إدارة فريق مكون من 250 موظفاً بشكل منفرد.",
           "إنجاز 75 مشروعاً كبيراً خلال بضعة أشهر.",
           "خفض التكاليف التشغيلية بنسبة 95% خلال الشهر الأول.",
           "التعامل مع أكثر من 3000 طلب من العملاء يومياً بمفردي."],
    "ckb": ["زیادکردنی داهاتی کۆمپانیا بە ڕێژەی 900% لە ماوەی سێ مانگدا.",
            "بەڕێوەبردنی تیمێکی 250 کەسی بە تەنها.",
            "تەواوکردنی 75 پرۆژەی گەورە لە ماوەی چەند مانگێکدا.",
            "کەمکردنەوەی خەرجی کارپێکردن بە ڕێژەی 95% لە مانگی یەکەمدا.",
            "وەڵامدانەوەی زیاتر لە 3000 داواکاری کڕیار ڕۆژانە بە تەنها."],
}
# executive titles used for the "inflated_title" injection ({dept} = department of the job type)
INFLATED_TITLES = {
    "en": ["Director of {dept}", "Chief {dept} Officer", "Head of {dept}", "Vice President, {dept}"],
    "ar": ["مدير عام {dept}", "رئيس قسم {dept}", "نائب الرئيس لشؤون {dept}"],
    "ckb": ["بەڕێوەبەری گشتی {dept}", "سەرۆکی بەشی {dept}", "جێگری سەرۆک بۆ کاروباری {dept}"],
}
# common English misspellings of words that occur in the templates (correct -> wrong)
MISSPELLINGS_EN = {
    "prepared": "prepaird", "managed": "manged", "coordinated": "cordinated", "reviewed": "reveiwed",
    "organized": "orgnized", "supported": "suported", "delivered": "deliverd", "handled": "handeled",
    "colleagues": "collegues", "efficiency": "efficency", "accuracy": "accurracy", "productivity": "productivty",
    "satisfaction": "satisfacion", "experience": "experiance", "management": "managment",
    "responsible": "responsable", "professional": "proffesional", "learning": "lerning",
    "organization": "organizaton", "continuous": "continous", "committed": "commited", "reliable": "relaible",
    "position": "postion", "challenging": "chalenging", "daily": "dayly", "members": "memebers",
    "quality": "qualty", "improved": "improoved", "operations": "operatons", "department": "departmant",
    "focus": "foccus", "demonstrated": "demonstarted", "strong": "strogn", "background": "backround",
    "records": "recrods", "applying": "appling", "motivated": "motivatted", "skilled": "skiled",
}
# Sorani letters commonly typed with their plain look-alikes (spelling-error injection)
CKB_LOOKALIKE = {"ڕ": "ر", "ڵ": "ل", "ێ": "ی", "ۆ": "و", "ە": "ه"}

# Words that must never appear in CV text (they are label values). Checked token-wise per language.
BANNED_WORDS = {
    "en": ("excellent", "good", "average", "weak", "unrelated", "strong_hire", "interview", "maybe", "reject"),
    "ar": ("ممتاز", "ممتازة", "جيد", "جيدة", "جيداً", "متوسط", "متوسطة", "ضعيف", "ضعيفة"),
    "ckb": ("نایاب", "باش", "باشە", "مامناوەند", "لاواز"),
}

# --------------------------------------------------------------------------------------------- job descriptions
EMPLOYMENT_WORDS = {
    "full_time": ("Full-time", "دوام كامل", "کاتی تەواو"), "part_time": ("Part-time", "دوام جزئي", "نیوەکاتی"),
    "contract": ("Contract", "عقد", "گرێبەست"), "temporary": ("Temporary", "مؤقت", "کاتی"),
    "internship": ("Internship", "تدريب", "ڕاهێنان"),
}
JD_TEXT = {
    "en": {"dept": "Department", "loc": "Location", "etype": "Employment type", "about": "About the role",
           "resp": "Key responsibilities", "req": "Requirements", "skills": "Required skills", "nice": "Nice to have",
           "langs": "Languages",
           "intro": ["We are looking for a {title} to join our {dept} team in {city}.",
                     "Our organization is hiring a {title} to support its growing {dept} operations in {city}.",
                     "An opportunity for a {title} with a background in {field} to work with our team in {city}."],
           "years0": "No prior experience required (fresh graduates are welcome)",
           "years": "At least {y} years of experience in {field}", "years1": "At least 1 year of experience in {field}",
           "edu": {"any": "No specific degree required", "high_school": "High school diploma",
                   "diploma": "Diploma in {f} or a related field", "bachelor": "Bachelor's degree in {f} or a related field",
                   "master": "Master's degree in {f}", "phd": "PhD in {f}"},
           "sep": ", "},
    "ar": {"dept": "القسم", "loc": "الموقع", "etype": "نوع الدوام", "about": "عن الوظيفة", "resp": "المهام الرئيسية",
           "req": "المتطلبات", "skills": "المهارات المطلوبة", "nice": "مهارات إضافية مرغوبة", "langs": "اللغات",
           "intro": ["نبحث عن {title} للانضمام إلى فريق {dept} في {city}.",
                     "تعلن مؤسستنا عن حاجتها إلى {title} لدعم أعمال قسم {dept} في {city}.",
                     "فرصة عمل لشغل وظيفة {title} لمن يمتلك خلفية في مجال {field} في {city}."],
           "years0": "لا تشترط خبرة سابقة (يرحب بالخريجين الجدد)",
           "years": "خبرة لا تقل عن {y} في مجال {field}", "years1": "خبرة لا تقل عن سنة واحدة في مجال {field}",
           "edu": {"any": "لا يشترط مؤهل علمي محدد", "high_school": "شهادة الدراسة الإعدادية",
                   "diploma": "دبلوم في {f} أو تخصص ذي صلة", "bachelor": "شهادة بكالوريوس في {f} أو تخصص ذي صلة",
                   "master": "شهادة ماجستير في {f}", "phd": "شهادة دكتوراه في {f}"},
           "sep": "، "},
    "ckb": {"dept": "بەش", "loc": "شوێن", "etype": "جۆری کار", "about": "دەربارەی کارەکە", "resp": "ئەرکە سەرەکییەکان",
            "req": "مەرجەکان", "skills": "کارامەییە پێویستەکان", "nice": "کارامەییە زیادەکان", "langs": "زمانەکان",
            "intro": ["پێویستمان بە {title} هەیە بۆ تیمی {dept} لە {city}.",
                      "دامەزراوەکەمان {title} دادەمەزرێنێت بۆ پشتگیریکردنی کارەکانی بەشی {dept} لە {city}.",
                      "هەلی کار بۆ {title} کە پاشخانی هەبێت لە بواری {field} لە {city}."],
            "years0": "ئەزموونی پێشوو پێویست نییە (دەرچووانی نوێ بەخێربێن)",
            "years": "لانیکەم {y} ساڵ ئەزموون لە بواری {field}", "years1": "لانیکەم 1 ساڵ ئەزموون لە بواری {field}",
            "edu": {"any": "بڕوانامەی دیاریکراو پێویست نییە", "high_school": "بڕوانامەی ئامادەیی",
                    "diploma": "دبلۆم لە {f} یان بوارێکی پەیوەندیدار",
                    "bachelor": "بڕوانامەی بەکالۆریۆس لە {f} یان بوارێکی پەیوەندیدار",
                    "master": "بڕوانامەی ماستەر لە {f}", "phd": "بڕوانامەی دکتۆرا لە {f}"},
            "sep": "، "},
}
