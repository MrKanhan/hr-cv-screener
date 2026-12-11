"""Rule-based checker of the offline Local Model: date parsing (EN/AR/CKB), timeline / claim / contact / section
rules, spelling and grammar, message rendering, numeric summary and speed. Offline and deterministic."""
from __future__ import annotations

import re
import time
from datetime import date

import pytest

from app.schemas import Mistake, RedFlag
from app.services.local.checker import SUMMARY_KEYS, run_checks, summarize_report, validate_email, validate_phone
from app.services.local.dates import normalize_digits, parse_date_ranges
from app.services.local import messages as messages_mod
from app.services.local.messages import LANGS, render, to_schema
from app.services.local.spell import warm_up
from app.services.local.types import ISSUE_CODES, Finding

TODAY = date(2026, 12, 1)
ARABIC_SCRIPT = re.compile(r"[؀-ۿ]")


def codes(report) -> list[str]:
    return [f.code for f in report.findings]


def red_codes(report) -> set[str]:
    return {f.code for f in report.findings if f.kind == "red_flag"}


def by_code(report, code: str) -> list[Finding]:
    return [f for f in report.findings if f.code == code]


def ym(d: date | None):
    return None if d is None else (d.year, d.month)


def work_cv(entries: str, extra: str = "", summary: str = "", skills: str = "Excel, Accounting, Reporting") -> str:
    """Small but complete English CV around the given experience entries."""
    return f"""Lana Hassan
Accountant
lana.hassan@example.com | +964 750 123 4567 | Erbil, Iraq

Summary
{summary or "Accountant focused on accurate reporting and month-end closing."}

Experience
{entries}

Education
BSc in Accounting, Salahaddin University, 2008 - 2012
{extra}
Skills
{skills}

Languages
Kurdish (native), English (fluent)
"""


CLEAN_EN = """Karwan Ahmed
Senior Software Engineer
Erbil, Kurdistan Region, Iraq | karwan.ahmed@example.com | +964 750 123 4567

Professional Summary
Software engineer with 10 years of experience building web applications with Python, Django and PostgreSQL.

Work Experience
Senior Software Engineer | Korek Telecom, Erbil | Jan 2021 – Present
• Led a team of 5 developers building billing services in Python and Django on AWS.
• Migrated legacy services to Kubernetes and Docker, cutting deployment time by 60%.
• Designed PostgreSQL schemas and optimised slow queries.

Software Engineer | Asiacell, Sulaymaniyah | Mar 2018 – Dec 2020
• Built REST APIs with Django REST Framework and integrated payment gateways.
• Wrote unit tests with pytest and set up CI/CD pipelines in GitLab.

Junior Developer | Tishk Software House, Erbil | Jun 2016 – Feb 2018
• Developed internal tools in Python and JavaScript (React).
• Maintained MySQL databases and wrote reporting scripts.

Education
BSc in Computer Science, Salahaddin University, Erbil | 2012 – 2016

Skills
Python, Django, PostgreSQL, Docker, Kubernetes, JavaScript, React, Git, AWS, Communication, Teamwork

Languages
Kurdish (native), Arabic (fluent), English (fluent)

Personal Information
Date of Birth: 14/03/1994
Marital status: Single
Nationality: Iraqi
"""

CLEAN_AR = """أحمد علي حسن
مهندس برمجيات أول
بغداد، العراق | البريد الإلكتروني: ahmed.ali@example.com | الهاتف: ‎+964 770 123 4567

الملخص المهني
مهندس برمجيات لديه خبرة 8 سنوات في تطوير تطبيقات الويب.

الخبرة العملية
مهندس برمجيات أول - شركة زين العراق
كانون الثاني ٢٠٢٢ – حتى الآن
• قيادة فريق من المطورين لبناء خدمات Python و Django.
• تصميم قواعد بيانات PostgreSQL.

مطور برمجيات - شركة آسياسيل
آذار ٢٠١٨ - كانون الأول ٢٠٢١
• تطوير واجهات برمجية باستخدام Django و PostgreSQL.

التعليم
بكالوريوس علوم الحاسوب - جامعة بغداد - ٢٠١٤ - ٢٠١٨

المهارات
Python، Django، PostgreSQL، العمل الجماعي

اللغات
العربية (اللغة الأم)، الإنجليزية (جيد جدًا)

المعلومات الشخصية
تاريخ الميلاد: ١٢ آب ١٩٩٥
الحالة الاجتماعية: أعزب
"""

CLEAN_CKB = """ڕێبوار کەریم
ئەندازیاری نەرمەکاڵا
هەولێر | ئیمەیڵ: rebwar.karim@example.com | مۆبایل: ۰۷۵۰ ۱۲۳ ۴۵۶۷

پوختە
ئەندازیاری نەرمەکاڵا خاوەنی ٥ ساڵ ئەزموون لە پەرەپێدانی وێب.

ئەزموونی کار
ئەندازیاری نەرمەکاڵا - کۆمپانیای کۆڕەک
کانوونی دووەم ٢٠٢٣ - ئێستا
• پەرەپێدانی خزمەتگوزارییەکان بە Python و Django و Docker.

گەشەپێدەری وێب - ئاسیاسێڵ
ئازار ۲۰۲۱ تا کانوونی یەکەم ۲۰۲۲
• دروستکردنی API بە Django.

خوێندن
بەکالۆریۆس لە زانستی کۆمپیوتەر - زانکۆی سەلاحەدین - ۲۰۱۶ - ۲۰۲۰

کارامەییەکان
Python، Django، Docker، کاری بەکۆمەڵ

زمانەکان
کوردی (زمانی دایک)، ئینگلیزی (باش)

زانیاریی کەسی
بەرواری لەدایکبوون: ۱۹۹۸/۰۵/۱۲
"""


@pytest.fixture(scope="module", autouse=True)
def _warm():
    warm_up()


# ------------------------------------------------------------------------------------------------ digits & dates
def test_normalize_digits_arabic_indic_and_persian():
    assert normalize_digits("٢٠١٩ - ۲۰۲۱") == "2019 - 2021"
    assert normalize_digits("۰۷۵۰ ١٢٣") == "0750 123"
    assert normalize_digits("abc 123") == "abc 123"


def _one_range(line: str, heading: str = "Experience"):
    rs = parse_date_ranges(f"{heading}\n{line}\n", TODAY)
    assert len(rs) == 1, (line, rs)
    return rs[0]


@pytest.mark.parametrize("line,start,end", [
    ("Accountant, Korek | Jan 2019 - Mar 2021", (2019, 1), (2021, 3)),
    ("Accountant | January 2019 – Present", (2019, 1), None),
    ("Accountant | 03/2017 - 06/2019", (2017, 3), (2019, 6)),
    ("Accountant | 2017/03 – 2019/06", (2017, 3), (2019, 6)),
    ("Accountant | 03.2017-06.2019", (2017, 3), (2019, 6)),
    ("Accountant | Sep 2015 to Aug 2016", (2015, 9), (2016, 8)),
    ("Accountant | Feb 2020 until now", (2020, 2), None),
    ("Accountant | Oct 2019 - Current", (2019, 10), None),
])
def test_parse_english_formats(line, start, end):
    r = _one_range(line)
    assert r.kind == "work"
    assert ym(r.start) == start
    assert ym(r.end) == end


def test_parse_year_only_range():
    r = _one_range("Accountant, Asiacell | 2018 - 2020")
    assert (r.start.year, r.end.year) == (2018, 2020)


@pytest.mark.parametrize("line,start,end", [
    ("محاسب - شركة زين\nكانون الثاني ٢٠٢٠ – حتى الآن", (2020, 1), None),            # Levantine / Iraqi months
    ("محاسب - شركة زين\nتشرين الأول ٢٠١٨ إلى حزيران ٢٠١٩", (2018, 10), (2019, 6)),
    ("محاسب - شركة زين\nمارس ٢٠١٩ - ديسمبر ٢٠٢١", (2019, 3), (2021, 12)),             # Egyptian / Gulf months
    ("محاسب - شركة زين\nيناير 2020 - الآن", (2020, 1), None),
    ("محاسب - شركة زين\nأيلول ٢٠١٥ حتى آب ٢٠١٧", (2015, 9), (2017, 8)),
])
def test_parse_arabic(line, start, end):
    r = _one_range(line, "الخبرة العملية")
    assert r.kind == "work"
    assert ym(r.start) == start and ym(r.end) == end


@pytest.mark.parametrize("line,start,end", [
    ("ژمێریار - کۆمپانیای کۆڕەک\nکانوونی دووەم ۲۰۲۰ - ئێستا", (2020, 1), None),
    ("ژمێریار - کۆمپانیای کۆڕەک\nتشرینی یەکەم ۲۰۱۸ بۆ حوزەیران ۲۰۱۹", (2018, 10), (2019, 6)),
    ("ژمێریار - کۆمپانیای کۆڕەک\nئازار ۲۰۱۷ تا ئەیلوول ۲۰۱۸", (2017, 3), (2018, 9)),
    ("ژمێریار - کۆمپانیای کۆڕەک\n۲۰۱۵ - هەتا ئێستا", (2015, None), None),
    ("ژمێریار - کۆمپانیای کۆڕەک\n۰۳/۲۰۱۷ - ۰۶/۲۰۱۹", (2017, 3), (2019, 6)),
])
def test_parse_kurdish_sorani(line, start, end):
    r = _one_range(line, "ئەزموونی کار")
    assert r.kind == "work"
    assert r.start.year == start[0]
    if start[1]:
        assert r.start.month == start[1]
    assert ym(r.end) == end


def test_rtl_marks_and_tatweel_are_ignored():
    r = _one_range("محاسب\n‏كانـــون الثاني ٢٠٢٠‏ – ‏حتى الآن", "الخبرة العملية")
    assert ym(r.start) == (2020, 1) and r.end is None


def test_classification_by_section_and_degree_keywords():
    text = ("Experience\nAccountant | Korek | Jan 2019 - Mar 2021\n\n"
            "Education\nBSc Accounting, Salahaddin University, 2014 - 2018\nMSc Finance, 2021\n")
    rs = parse_date_ranges(text, TODAY)
    kinds = sorted((r.kind, r.start.year) for r in rs)
    assert kinds == [("education", 2014), ("education", 2021), ("work", 2019)]
    single = [r for r in rs if r.start.year == 2021][0]
    assert single.start == single.end                       # a single graduation year counts as a date


def test_dob_lines_are_ignored_entirely():
    text = ("Personal\nDate of Birth: 1990 - 1991\nتاريخ الميلاد: ١٩٩٠\nبەرواری لەدایکبوون: ۱۹۹۸/۰۵/۱۲\n"
            "Experience\nAccountant | Jan 2019 - Mar 2021\n")
    rs = parse_date_ranges(text, TODAY)
    assert [r.start.year for r in rs] == [2019]
    rep = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.",
                             extra="Date of birth: 2025 - 2020\nAge: 12\n"), today=TODAY)
    assert all("birth" not in f.evidence_quote.lower() and "Age" not in f.evidence_quote for f in rep.findings)
    assert "degree_dates_impossible" not in codes(rep)


# ------------------------------------------------------------------------------------------------ timeline rules
def test_overlap_more_than_one_month_is_flagged():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2018 - Dec 2020\n• Prepared reports.\n\n"
                             "Auditor | Zain | Jan 2020 - Present\n• Audited branches."), today=TODAY)
    f = by_code(rep, "date_overlap")
    assert len(f) == 1 and f[0].params["months"] == 12 and f[0].severity == "high"


def test_part_time_overlap_is_low_severity():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2018 - Dec 2020\n• Prepared reports.\n\n"
                             "Part-time Bookkeeper (freelance) | Jan 2019 - Dec 2019\n• Kept books."), today=TODAY)
    f = by_code(rep, "date_overlap")
    assert len(f) == 1 and f[0].severity == "low"


def test_one_month_overlap_and_year_only_adjacency_are_not_flagged():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2018 - Jun 2020\n• Prepared reports.\n\n"
                             "Auditor | Zain | Jun 2020 - Present\n• Audited branches."), today=TODAY)
    assert "date_overlap" not in codes(rep)
    rep = run_checks(work_cv("Accountant | Korek | 2016 - 2019\n• Prepared reports.\n\n"
                             "Auditor | Zain | 2019 - 2022\n• Audited branches.\n\n"
                             "Controller | Rwanga | 2022 - Present\n• Led closing."), today=TODAY)
    assert not {"date_overlap", "timeline_gap"} & set(codes(rep))


def test_gap_over_six_months_flagged_four_months_not():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2016 - Dec 2018\n• Prepared reports.\n\n"
                             "Auditor | Zain | Oct 2019 - Present\n• Audited branches."), today=TODAY)
    gaps = by_code(rep, "timeline_gap")
    assert len(gaps) == 1 and gaps[0].params["months"] == 9 and gaps[0].severity == "low"
    rep = run_checks(work_cv("Accountant | Korek | Jan 2016 - Dec 2018\n• Prepared reports.\n\n"
                             "Auditor | Zain | May 2019 - Present\n• Audited branches."), today=TODAY)
    assert "timeline_gap" not in codes(rep)


def test_experience_claim_exceeding_dated_roles():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2022 - Present\n• Prepared reports.",
                             summary="Accountant with 10 years of experience in auditing."), today=TODAY)
    f = by_code(rep, "experience_mismatch")
    assert len(f) == 1 and f[0].params["claimed"] == 10 and rep.claimed_years == 10
    assert f[0].evidence_quote == "Accountant with 10 years of experience in auditing."
    ok = run_checks(work_cv("Accountant | Korek | Jan 2018 - Present\n• Prepared reports.",
                            summary="Accountant with 9 years of experience."), today=TODAY)
    assert "experience_mismatch" not in codes(ok)


def test_experience_claim_arabic_and_kurdish():
    ar = CLEAN_AR.replace("خبرة 8 سنوات", "خبرة 15 سنة")
    assert "experience_mismatch" in codes(run_checks(ar, today=TODAY))
    ckb = CLEAN_CKB.replace("٥ ساڵ ئەزموون", "١٢ ساڵ ئەزموون")
    assert "experience_mismatch" in codes(run_checks(ckb, today=TODAY))


def test_impossible_degree_dates():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.",
                             extra="MSc Finance, University of Duhok, 2019 - 2017\n"), today=TODAY)
    assert [f.params["variant"] for f in by_code(rep, "degree_dates_impossible")] == ["end_before_start"]
    rep = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.",
                             extra="MSc Finance, University of Duhok, 2026 - 2029\n"), today=TODAY)
    assert [f.params["variant"] for f in by_code(rep, "degree_dates_impossible")] == ["future"]
    rep = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.",
                             extra="MSc Finance, University of Duhok, 2026 - 2028 (expected)\n"), today=TODAY)
    assert "degree_dates_impossible" not in codes(rep)
    rep = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.",
                             extra="MSc Finance, University of Duhok, 2004 - 2006\n"), today=TODAY)
    assert [f.params["variant"] for f in by_code(rep, "degree_dates_impossible")] == ["order"]


def test_seniority_title_on_short_career():
    rep = run_checks(work_cv("Senior Accountant | Korek | Jan 2025 - Present\n• Prepared reports."), today=TODAY)
    f = by_code(rep, "seniority_mismatch")
    assert len(f) == 1 and f[0].params["required"] == 3
    rep = run_checks(work_cv("Director of Finance | Korek | Jan 2024 - Present\n• Prepared reports."), today=TODAY)
    assert "inflated_title" in codes(rep) and "seniority_mismatch" not in codes(rep)
    ar = CLEAN_AR.replace("آذار ٢٠١٨ - كانون الأول ٢٠٢١", "آذار ٢٠٢١ - كانون الأول ٢٠٢١").replace("خبرة 8 سنوات", "خبرة")
    ar = ar.replace("مهندس برمجيات أول - شركة زين العراق", "مدير عام - شركة زين العراق")
    assert "inflated_title" in codes(run_checks(ar, today=TODAY))
    long_ok = run_checks(work_cv("Senior Accountant | Korek | Jan 2015 - Present\n• Prepared reports."), today=TODAY)
    assert not {"seniority_mismatch", "inflated_title"} & set(codes(long_ok))


def test_implausible_achievement_claims():
    for bullet in ("• Increased company revenue by 900% in three months.",
                   "• Single-handedly managed a team of 250 employees.",
                   "• Completed 75 major projects within a few months."):
        rep = run_checks(work_cv(f"Accountant | Korek | Jan 2015 - Present\n• Prepared reports.\n{bullet}"),
                         today=TODAY)
        f = by_code(rep, "unrealistic_claim")
        assert len(f) == 1 and f[0].params["variant"] == "achievement", bullet
    normal = run_checks(work_cv("Accountant | Korek | Jan 2015 - Present\n• Cut closing time by 30% for a team "
                                "of 6."), today=TODAY)
    assert "unrealistic_claim" not in codes(normal)


# ------------------------------------------------------------------------------------------------ contact & sections
@pytest.mark.parametrize("value,ok", [
    ("+964 750 123 4567", True), ("07501234567", True), ("0750 123 4567", True), ("(+964) 770 123 4567", True),
    ("+964-781-123-4567", True), ("+44 7700 900123", True), ("+1 (202) 555-0123", True),
    ("0750 123 45", False), ("+964 750 12O 4567", False), ("0750 123 4567 123 45", False), ("075012345678", False),
])
def test_validate_phone(value, ok):
    assert validate_phone(value) is ok


@pytest.mark.parametrize("value,ok", [
    ("a.b@example.com", True), ("lana_99@mail.example.org", True),
    ("a.b@example", False), ("a@@example.com", False), ("a.b.example.com", False), ("a@b..com", False),
])
def test_validate_email(value, ok):
    assert validate_email(value) is ok


def test_invalid_email_and_phone_are_flagged_with_evidence():
    cv = work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.").replace(
        "lana.hassan@example.com | +964 750 123 4567", "lana.hassan@example | Phone: 0750 123 45")
    rep = run_checks(cv, today=TODAY)
    assert [f.evidence_quote for f in by_code(rep, "email_invalid")] == ["lana.hassan@example"]
    assert [f.evidence_quote for f in by_code(rep, "phone_invalid")] == ["0750 123 45"]
    assert "missing_contact" not in codes(rep)
    for broken in ("lana hassan @example.com", "lana.hassan.example.com", "+964 750 1O3 4567"):
        cv2 = cv.replace("lana.hassan@example | Phone: 0750 123 45", broken + " | +964 770 111 2222")
        if "@" not in broken and "example" not in broken:
            cv2 = cv.replace("lana.hassan@example | Phone: 0750 123 45", "lana@example.com | " + broken)
        rep2 = run_checks(cv2, today=TODAY)
        bad = by_code(rep2, "email_invalid") + by_code(rep2, "phone_invalid")
        assert [f.evidence_quote for f in bad] == [broken], broken


def test_missing_contact_and_sections():
    text = "Lana Hassan\nAccountant\n\nSummary\nAccountant focused on reporting.\n"
    rep = run_checks(text, today=TODAY)
    missing = sorted(f.params.get("field") or f.params.get("section") for f in rep.findings
                     if f.code in ("missing_contact", "missing_section"))
    assert missing == ["education", "email_phone", "experience", "languages", "skills"]
    assert all(f.kind == "mistake" for f in rep.findings)


def test_conflicting_contacts_but_not_the_same_phone_twice():
    cv = work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.")
    rep = run_checks(cv + "\nContact: lana.h77@example.net\n", today=TODAY)
    f = by_code(rep, "contact_inconsistent")
    assert len(f) == 1 and f[0].params["field"] == "email" and "lana.h77@example.net" in f[0].evidence_quote
    same = run_checks(cv + "\nMobile: 0750 123 4567\n", today=TODAY)
    assert "contact_inconsistent" not in codes(same)


def test_skill_without_evidence():
    entries = ("Accountant | Korek | Jan 2015 - Present\n• Prepared monthly reports in Excel and QuickBooks.\n"
               "• Reconciled bank accounts and supported audits with SQL queries for the finance team.\n"
               "• Built Power BI dashboards for management and trained new staff on Excel.")
    rep = run_checks(work_cv(entries, skills="Excel, QuickBooks, SQL, Power BI, SAP, Communication"), today=TODAY)
    f = by_code(rep, "skill_without_evidence")
    assert [x.evidence_quote for x in f] == ["SAP"] and f[0].severity == "low"


# ------------------------------------------------------------------------------------------------ spelling & grammar
def test_english_misspellings_without_false_positives_on_tech_terms():
    entries = ("Data Engineer | Korek | Jan 2015 - Present\n"
               "• Managed PostgreSQL clusters on Kubernetes and wrote Terraform modules for the platform team.\n"
               "• Prepaird monthly reports and improoved the managment of the data warehouse with Airflow.")
    rep = run_checks(work_cv(entries, skills="PostgreSQL, Kubernetes, Terraform, Airflow"), today=TODAY)
    sp = by_code(rep, "spelling")
    assert {f.evidence_quote: f.params["suggestion"] for f in sp} == {
        "Prepaird": "Prepared", "improoved": "improved", "managment": "management"}
    assert not {"PostgreSQL", "Kubernetes", "Terraform", "Airflow"} & {f.evidence_quote for f in sp}
    many = " ".join(["recieve", "acheive", "definately", "seperate", "occured", "begining", "untill", "wich"])
    rep = run_checks(work_cv(f"Accountant | Korek | Jan 2015 - Present\n• I will {many} things on time."),
                     today=TODAY)
    assert 1 <= len(by_code(rep, "spelling")) <= 5


def test_arabic_and_kurdish_spelling():
    ar = CLEAN_AR.replace("• تصميم قواعد بيانات PostgreSQL.",
                          "• تصميم قواعد بيانات PostgreSQL وتحسين أدائها بنسبه كبيرة لدعم فريق العمل.")
    sp = by_code(run_checks(ar, today=TODAY), "spelling")
    assert [(f.evidence_quote, f.params["suggestion"]) for f in sp] == [("بنسبه", "بنسبة")]
    assert not by_code(run_checks(CLEAN_AR, today=TODAY), "spelling")
    ckb = CLEAN_CKB.replace("• دروستکردنی API بە Django.",
                            "• دروستکردنی API بە Django و ڕێکخستنی کاری تیم و رێکخراو بۆ کهسانی نوێ.")
    sp = {f.evidence_quote: f.params["suggestion"] for f in by_code(run_checks(ckb, today=TODAY), "spelling")}
    assert sp == {"رێکخراو": "ڕێکخراو", "کهسانی": "کەسانی"}


def test_web_addresses_are_not_broken_emails():
    cv = work_cv("Accountant | Korek | Jan 2015 - Present\n• Prepared reports.").replace(
        "| Erbil, Iraq", "| outlook.live.com | www.lana.example.com | Erbil, Iraq")
    assert "email_invalid" not in codes(run_checks(cv, today=TODAY))


def test_grammar_rules():
    for sent in ("I has worked with many clients from different sectors.",
                 "Responsible of prepare the monthly reports for the management.",
                 "The tasks was completed on time and with high accuracy."):
        rep = run_checks(work_cv(f"Accountant | Korek | Jan 2015 - Present\n• {sent}"), today=TODAY)
        assert [f.evidence_quote for f in by_code(rep, "grammar")] == [sent]
    ar = CLEAN_AR.replace("• تصميم قواعد بيانات PostgreSQL.", "• ساعدت الزملاء في حل المشاكل بشكل يومية.")
    assert "grammar" in codes(run_checks(ar, today=TODAY))
    ckb = CLEAN_CKB.replace("• دروستکردنی API بە Django.", "• من ڕۆژانە ڕاپۆرت ئامادە دەکات.")
    assert "grammar" in codes(run_checks(ckb, today=TODAY))


def test_formatting_inconsistent_date_styles():
    rep = run_checks(work_cv("Accountant | Korek | Jan 2019 - Present\n• Prepared reports.\n\n"
                             "Auditor | Zain | 03/2016 - 12/2018\n• Audited branches."), today=TODAY)
    f = by_code(rep, "formatting")
    assert len(f) == 1 and f[0].evidence_quote == "03/2016 - 12/2018"


# ------------------------------------------------------------------------------------------------ clean CVs, evidence
@pytest.mark.parametrize("cv", [CLEAN_EN, CLEAN_AR, CLEAN_CKB], ids=["en", "ar", "ckb"])
def test_clean_cv_has_no_red_flags(cv):
    rep = run_checks(cv, today=TODAY)
    assert red_codes(rep) == set(), [(f.code, f.evidence_quote) for f in rep.findings]
    assert not codes(rep), [(f.code, f.evidence_quote) for f in rep.findings]
    assert rep.emails and rep.phones and rep.computed_years > 4


def test_protected_attributes_never_change_the_findings():
    stripped = CLEAN_EN.split("Personal Information")[0]
    variant = stripped + "Personal Information\nDate of Birth: 01/01/2005\nGender: Female\nReligion: Other\n"
    assert codes(run_checks(stripped, today=TODAY)) == codes(run_checks(variant, today=TODAY)) == []


PROBLEM_CVS = [
    work_cv("Senior Accountant | Korek | Jan 2018 - Dec 2020\n• Prepared reports.\n\n"
            "Auditor | Zain | Jan 2020 - Present\n• Increased revenue by 900% in three months.\n\n"
            "Clerk | Rwanga | 2010 - 2012",
            summary="Accountant with 20 years of experience.",
            extra="MSc Finance, University of Duhok, 2004 - 2006\nDiploma, 2029\n") + "Email: lana.x@example.net\n",
    CLEAN_AR.replace("آذار ٢٠١٨ - كانون الأول ٢٠٢١", "آذار ٢٠١٨ - كانون الأول ٢٠٢٣").replace("٢٠١٤ - ٢٠١٨", "٢٠١٨ - ٢٠١٤"),
    CLEAN_CKB.replace("ئازار ۲۰۲۱ تا کانوونی یەکەم ۲۰۲۲", "ئازار ۲۰۱۰ تا کانوونی یەکەم ۲۰۱۲")
             .replace("٥ ساڵ", "١٥ ساڵ"),
]


@pytest.mark.parametrize("cv", PROBLEM_CVS, ids=["en", "ar", "ckb"])
def test_every_red_flag_quotes_the_cv_verbatim(cv):
    rep = run_checks(cv, today=TODAY)
    flags = [f for f in rep.findings if f.kind == "red_flag"]
    assert len(flags) >= 2
    for f in flags:
        assert f.evidence_quote and f.evidence_quote in cv, (f.code, f.evidence_quote)
    for f in rep.findings:
        assert not f.evidence_quote or f.evidence_quote in cv, (f.code, f.evidence_quote)


# ------------------------------------------------------------------------------------------------ messages
def _sample_finding(code: str) -> Finding:
    kind = ISSUE_CODES[code][0]
    params = {"word": "managment", "suggestion": "management", "phrase": "have have", "section": "skills",
              "field": "email", "value": "x@y", "a": ["01/2019", "12/2020"], "b": ["01/2020", None], "months": 12,
              "claimed": 10, "computed": 2.5, "title": "Director of Finance", "years": 2, "required": 5,
              "skill": "SAP", "degree": "MSc Finance", "start": "2019", "end": "2017", "values": ["a@b.c", "d@e.f"],
              "line": 7}
    return Finding(code, "medium", params, "evidence text" if kind == "red_flag" else "", "experience")


@pytest.mark.parametrize("code", sorted(ISSUE_CODES))
@pytest.mark.parametrize("lang", LANGS)
def test_render_every_code_in_every_language(code, lang):
    out = render(_sample_finding(code), lang)
    assert out["detail"].strip() and "{" not in out["detail"]
    assert out["category"] == ISSUE_CODES[code][1]
    if ISSUE_CODES[code][0] == "red_flag":
        assert out["suggested_interview_question"].strip()
        assert out["evidence_quote"] == "evidence text"
    if lang in ("ar", "ckb"):
        assert ARABIC_SCRIPT.search(out["detail"])
    if lang == "ckb" and ISSUE_CODES[code][0] == "red_flag":
        assert ARABIC_SCRIPT.search(out["suggested_interview_question"])


_FULL_PARAMS = {
    "word": "managment", "suggestion": "management", "phrase": "have have", "section": "skills", "field": "email",
    "value": "x@y", "a": ["01/2019", "12/2020"], "b": ["01/2020", None], "months": 12, "part_time": False,
    "claimed": 10, "computed": 2.5, "title": "Director of Finance", "from_title": "Junior Accountant", "years": 2,
    "required": 5, "skill": "SAP", "degree": "MSc Finance", "other_degree": "BSc Accounting", "other_start": "2014",
    "start": "2019", "end": "2017", "values": ["a@b.c", "d@e.f"], "tech": "kubernetes", "max_years": 12,
    "claim": "Increased revenue by 900% in three months.", "kind": "percent", "title_a": "Accountant",
    "title_b": "Auditor", "line": 7,
}


@pytest.mark.parametrize("key", sorted(messages_mod._T, key=str))
def test_render_every_template_variant(key):
    code, variant = key
    kind = ISSUE_CODES[code][0]
    f = Finding(code, "medium", dict(_FULL_PARAMS, variant=variant), "evidence text" if kind == "red_flag" else "",
                "experience")
    for lang in LANGS:
        out = render(f, lang)
        for text in (out["detail"], out["suggested_interview_question"]):
            assert "{" not in text and "None" not in text and '""' not in text and "\u201c\u201d" not in text, text
        assert out["detail"].strip()
        if kind == "red_flag":
            assert out["suggested_interview_question"].strip()


def test_render_variants_and_kurdish_letters():
    rep = run_checks(PROBLEM_CVS[0], today=TODAY)
    for f in rep.findings:
        for lang in LANGS:
            out = render(f, lang)
            assert out["detail"].strip() and "{" not in out["detail"] and "None" not in out["detail"]
    ckb_text = " ".join(render(f, "ckb")["detail"] for f in rep.findings)
    assert re.search(r"[ڕڵۆێە]", ckb_text)


def test_to_schema_returns_mistakes_and_red_flags():
    rep = run_checks(PROBLEM_CVS[0], today=TODAY)
    mistakes, flags = to_schema(rep, "en")
    assert flags and all(isinstance(x, RedFlag) for x in flags)
    assert all(isinstance(x, Mistake) for x in mistakes)
    assert all(x.evidence_quote and x.suggested_interview_question for x in flags)
    assert len(mistakes) + len(flags) == len(rep.findings)


def test_summarize_report_keys_and_values():
    rep = run_checks(PROBLEM_CVS[0], today=TODAY)
    s = summarize_report(rep)
    assert list(s) == SUMMARY_KEYS
    assert all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in s.values())
    assert s["n_date_overlap"] >= 1 and s["has_email"] == 1 and s["has_phone"] == 1
    assert s["claimed_years"] == 20 and s["max_red_flag_severity"] == 3
    assert s["n_red_flags"] + s["n_mistakes"] == s["n_findings"] == len(rep.findings)
    clean = summarize_report(run_checks(CLEAN_EN, today=TODAY))
    assert clean["n_findings"] == 0 and clean["section_experience"] == clean["section_skills"] == 1


# ------------------------------------------------------------------------------------------------ speed
def test_average_time_per_cv_is_fast():
    cvs = [CLEAN_EN, CLEAN_AR, CLEAN_CKB] + PROBLEM_CVS
    run_checks(CLEAN_EN, today=TODAY)
    t0 = time.perf_counter()
    for i in range(100):
        run_checks(cvs[i % len(cvs)], today=TODAY)
    avg_ms = (time.perf_counter() - t0) * 1000 / 100
    assert avg_ms < 50, avg_ms


# --- OCR visual order on right-to-left lines (orchestrator addition) ----------------------------------------
def test_reversed_years_on_rtl_ocr_line_are_not_flagged():
    from datetime import date as _d
    from app.services.local.checker import run_checks
    cv = ("ئەزموونی کار\nگەشەپێدەری باکئێند - کۆمپانیای نموونە\nنیسان 2022 - ئێستا\n"
          "خوێندن\nبەکالۆریۆس لە زانستی کۆمپیوتەر - زانکۆی نموونە\n2019 - 2015\n")
    ocr = run_checks(cv, None, _d(2026, 12, 1), visual_order=True)
    assert not [f for f in ocr.findings if f.code == "degree_dates_impossible"]
    assert ocr.education_ranges and ocr.education_ranges[0].start.year == 2015
    text_layer = run_checks(cv, None, _d(2026, 12, 1))          # logical order: genuinely reversed
    assert [f for f in text_layer.findings if f.code == "degree_dates_impossible"]


@pytest.mark.parametrize("heading,expected", [
    ("المهارات واللغات", "skills"),
    ("Skills & Languages", "skills"),
    ("کارامەییەکان و زمانەکان", "skills"),
    ("Languages and frameworks", None),   # not every part is a heading -> stays content
    ("Python و Django", None),
])
def test_combined_headings(heading, expected):
    from app.services.local.dates import _detect_heading, fold
    got = _detect_heading(fold(heading))
    assert (got[0] if got else None) == expected


def test_combined_skills_heading_is_not_missing_section():
    text = ("سارا أحمد\nsara@example.org\nالخبرة العملية\nمطوّرة - شركة مثال\n2019 - 2022\nالتعليم\n"
            "بكالوريوس علوم الحاسوب\n2014 - 2018\nالمهارات واللغات\nPython، Django، SQL\n"
            "العربية (لغة أم)، الإنجليزية (جيد جداً)\n")
    rep = run_checks(text, today=date(2026, 12, 1))
    assert rep.sections["skills"] is True
    assert not [f for f in rep.findings if f.code == "missing_section" and f.params.get("section") == "skills"]
