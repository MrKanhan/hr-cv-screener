"""Exports: leaderboard -> Excel / CSV, single candidate -> PDF report.

PDF note: Arabic-script text (Arabic and Sorani Kurdish) needs real OpenType shaping. Vazirmatn's static TTFs carry no
presentation-form glyphs for the Kurdish letters (ڕ ڵ ێ ە), so the reshaper+bidi route cannot join them. The report is
therefore laid out as HTML by MuPDF's Story engine (HarfBuzz shaping + bidi built in) with the bundled Vazirmatn fonts.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from html import escape
from pathlib import Path

from ..constants import RTL_LANGS, SCORE_KEYS, UI_LANGS
from ..models import Candidate
from .serializers import candidate_name, rank_info

FONT_DIR = Path(__file__).resolve().parent.parent / "static" / "fonts" / "ttf"

# --------------------------------------------------------------------------- translations
HEADERS = {
    "en": {
        "rank": "Rank", "name": "Name", "email": "Email", "current_title": "Current title",
        "total_years": "Years of experience", "cv_language": "CV language", "ai_score": "AI score",
        "hr_score": "HR score", "score": "Final score", "recommendation": "Recommendation",
        "confidence": "Confidence", "red_flag_count": "Items to verify", "max_severity": "Highest severity",
        "missing_required_count": "Missing required skills", "matched_skills": "Matched skills",
        "missing_skills": "Missing skills", "hr_status": "HR status", "original_name": "File name",
    },
    "ar": {
        "rank": "الترتيب", "name": "الاسم", "email": "البريد الإلكتروني", "current_title": "المسمى الحالي",
        "total_years": "سنوات الخبرة", "cv_language": "لغة السيرة الذاتية", "ai_score": "تقييم الذكاء الاصطناعي",
        "hr_score": "تقييم الموارد البشرية", "score": "النتيجة النهائية", "recommendation": "التوصية",
        "confidence": "درجة الثقة", "red_flag_count": "نقاط للتحقق", "max_severity": "أعلى درجة خطورة",
        "missing_required_count": "المهارات المطلوبة الناقصة", "matched_skills": "المهارات المطابقة",
        "missing_skills": "المهارات الناقصة", "hr_status": "حالة الموارد البشرية", "original_name": "اسم الملف",
    },
    "ckb": {
        "rank": "ڕیزبەندی", "name": "ناو", "email": "ئیمەیڵ", "current_title": "ناونیشانی کاری ئێستا",
        "total_years": "ساڵانی ئەزموون", "cv_language": "زمانی سیڤی", "ai_score": "نمرەی زیرەکی دەستکرد",
        "hr_score": "نمرەی سەرچاوە مرۆییەکان", "score": "نمرەی کۆتایی", "recommendation": "پێشنیار",
        "confidence": "متمانە", "red_flag_count": "خاڵی پشتڕاستکردنەوە", "max_severity": "بەرزترین ئاستی مەترسی",
        "missing_required_count": "تواناکانی داواکراوی ونبوو", "matched_skills": "توانا گونجاوەکان",
        "missing_skills": "توانا ونبووەکان", "hr_status": "دۆخی سەرچاوە مرۆییەکان", "original_name": "ناوی فایل",
    },
}
COLUMNS = ("rank", "name", "email", "current_title", "total_years", "cv_language", "ai_score", "hr_score",
           "score", "recommendation", "confidence", "red_flag_count", "max_severity",
           "missing_required_count", "matched_skills", "missing_skills", "hr_status", "original_name")

ENUMS = {
    "en": {
        "rec": {"strong_hire": "Strong hire", "interview": "Interview", "maybe": "Maybe", "reject": "Reject"},
        "sev": {"none": "None", "low": "Low", "medium": "Medium", "high": "High"},
        "hr": {"new": "New", "shortlisted": "Shortlisted", "rejected": "Rejected", "hired": "Hired"},
    },
    "ar": {
        "rec": {"strong_hire": "توظيف قوي", "interview": "مقابلة", "maybe": "ربما", "reject": "رفض"},
        "sev": {"none": "لا يوجد", "low": "منخفضة", "medium": "متوسطة", "high": "عالية"},
        "hr": {"new": "جديد", "shortlisted": "في القائمة المختصرة", "rejected": "مرفوض", "hired": "تم التوظيف"},
    },
    "ckb": {
        "rec": {"strong_hire": "دامەزراندنی بەهێز", "interview": "چاوپێکەوتن", "maybe": "لەوانەیە",
                "reject": "ڕەتکردنەوە"},
        "sev": {"none": "هیچ", "low": "نزم", "medium": "مامناوەند", "high": "بەرز"},
        "hr": {"new": "نوێ", "shortlisted": "لە لیستی کورت", "rejected": "ڕەتکراو", "hired": "دامەزراو"},
    },
}

REPORT = {
    "en": {
        "title": "Candidate evaluation report", "candidate": "Candidate", "job": "Position", "date": "Date",
        "ai_score": "AI score", "hr_score": "HR score", "hr_reason": "Reason for adjustment",
        "final": "Final score", "recommendation": "Recommendation", "confidence": "Confidence",
        "rank": "Rank", "years": "Years of experience", "current_title": "Current title",
        "subscores": "Sub-scores", "matched": "Matched skills", "missing": "Missing required skills",
        "strengths": "Strengths", "weaknesses": "Weaknesses", "mistakes": "Mistakes in the CV",
        "red_flags": "Possible inconsistencies to verify", "evidence": "Evidence from the CV",
        "question": "Suggested interview question", "summary": "Summary", "notes": "HR notes",
        "none": "None", "hr_status": "HR status",
        "disclaimer": "This report was prepared with AI assistance and is advisory only; the final decision "
                      "rests with a human reviewer. Items listed under possible inconsistencies are points to "
                      "verify, not accusations.",
        "sub": {"skills": "Skills", "experience": "Experience", "education": "Education",
                "languages": "Languages", "cv_quality": "CV quality"},
        "cat": {"date_overlap": "Date overlap", "timeline_gap": "Timeline gap", "inflated_title": "Inflated title",
                "skill_without_evidence": "Skill without evidence", "unrealistic_claim": "Unrealistic claim",
                "inconsistent_info": "Inconsistent information", "education_doubt": "Education doubt"},
        "mis": {"spelling": "Spelling", "grammar": "Grammar", "formatting": "Formatting",
                "missing_info": "Missing information", "contact_info": "Contact information"},
    },
    "ar": {
        "title": "تقرير تقييم المرشح", "candidate": "المرشح", "job": "الوظيفة", "date": "التاريخ",
        "ai_score": "تقييم الذكاء الاصطناعي", "hr_score": "تقييم مسؤول الموارد البشرية",
        "hr_reason": "سبب التعديل", "final": "النتيجة النهائية", "recommendation": "التوصية",
        "confidence": "درجة الثقة", "rank": "الترتيب", "years": "سنوات الخبرة", "current_title": "المسمى الحالي",
        "subscores": "التقييمات الفرعية", "matched": "المهارات المطابقة", "missing": "المهارات المطلوبة الناقصة",
        "strengths": "نقاط القوة", "weaknesses": "نقاط الضعف", "mistakes": "الأخطاء في السيرة الذاتية",
        "red_flags": "نقاط تحتاج إلى التحقق (تناقضات محتملة)", "evidence": "الدليل من السيرة الذاتية",
        "question": "سؤال مقترح للمقابلة", "summary": "الملخص", "notes": "ملاحظات الموارد البشرية",
        "none": "لا يوجد", "hr_status": "حالة الموارد البشرية",
        "disclaimer": "أُعدّ هذا التقرير بمساعدة الذكاء الاصطناعي وهو للاستئناس فقط؛ والقرار النهائي بيد "
                      "مسؤول التوظيف. البنود الواردة ضمن التناقضات المحتملة هي نقاط للتحقق وليست اتهامات.",
        "sub": {"skills": "المهارات", "experience": "الخبرة", "education": "التعليم",
                "languages": "اللغات", "cv_quality": "جودة السيرة الذاتية"},
        "cat": {"date_overlap": "تداخل في التواريخ", "timeline_gap": "فجوة زمنية",
                "inflated_title": "مسمى وظيفي مبالغ فيه", "skill_without_evidence": "مهارة بلا دليل",
                "unrealistic_claim": "ادعاء غير واقعي", "inconsistent_info": "معلومات غير متسقة",
                "education_doubt": "تساؤل حول المؤهل الدراسي"},
        "mis": {"spelling": "إملائي", "grammar": "نحوي", "formatting": "تنسيق",
                "missing_info": "معلومات ناقصة", "contact_info": "معلومات الاتصال"},
    },
    "ckb": {
        "title": "ڕاپۆرتی هەڵسەنگاندنی کاندید", "candidate": "کاندید", "job": "پۆست", "date": "بەروار",
        "ai_score": "نمرەی زیرەکی دەستکرد", "hr_score": "نمرەی بەرپرسی سەرچاوە مرۆییەکان",
        "hr_reason": "هۆکاری گۆڕانکاری", "final": "نمرەی کۆتایی", "recommendation": "پێشنیار",
        "confidence": "ئاستی متمانە", "rank": "ڕیزبەندی", "years": "ساڵانی ئەزموون",
        "current_title": "ناونیشانی کاری ئێستا", "subscores": "نمرە لاوەکییەکان",
        "matched": "توانا گونجاوەکان", "missing": "تواناکانی داواکراوی ونبوو",
        "strengths": "خاڵە بەهێزەکان", "weaknesses": "خاڵە لاوازەکان", "mistakes": "هەڵەکانی سیڤی",
        "red_flags": "خاڵەکانی پێویست بە پشتڕاستکردنەوە (ناتەباییی ئەگەری)",
        "evidence": "بەڵگە لە سیڤییەکە", "question": "پرسیاری پێشنیارکراو بۆ چاوپێکەوتن",
        "summary": "پوختە", "notes": "تێبینییەکانی سەرچاوە مرۆییەکان", "none": "هیچ نییە",
        "hr_status": "دۆخی سەرچاوە مرۆییەکان",
        "disclaimer": "ئەم ڕاپۆرتە بە یارمەتی زیرەکی دەستکرد ئامادەکراوە و تەنها بۆ ڕێنوێنییە؛ بڕیاری کۆتایی "
                      "بەدەست بەرپرسی دامەزراندنە. ئەو خاڵانەی لە بەشی ناتەباییی ئەگەریدا هاتوون پێویستیان "
                      "بە پشتڕاستکردنەوەیە و تۆمەت نین.",
        "sub": {"skills": "توانا", "experience": "ئەزموون", "education": "خوێندن",
                "languages": "زمانەکان", "cv_quality": "کوالیتی سیڤی"},
        "cat": {"date_overlap": "تێکەڵبوونی بەروارەکان", "timeline_gap": "بۆشایی کاتی",
                "inflated_title": "ناونیشانی کاری زیادەڕۆیی", "skill_without_evidence": "توانا بەبێ بەڵگە",
                "unrealistic_claim": "داواکاریی ناواقیعی", "inconsistent_info": "زانیاریی ناتەبا",
                "education_doubt": "گومان لە بڕوانامەی خوێندن"},
        "mis": {"spelling": "ڕێنووس", "grammar": "ڕێزمان", "formatting": "ڕێکخستن",
                "missing_info": "زانیاریی ونبوو", "contact_info": "زانیاریی پەیوەندی"},
    },
}


def norm_lang(lang: str | None, default: str = "en") -> str:
    return lang if lang in UI_LANGS else default


# --------------------------------------------------------------------------- score bands
def score_band(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 80:
        return "green"
    if score >= 60:
        return "blue"
    if score >= 40:
        return "orange"
    return "red"


_XL_COLORS = {  # band -> (fill, font)
    "green": ("C6EFCE", "006100"), "blue": ("DDEBF7", "1F4E79"),
    "orange": ("FFE5CC", "9C4A00"), "red": ("FFC7CE", "9C0006"),
}
_HTML_COLORS = {"green": "#2e7d32", "blue": "#1565c0", "orange": "#e65100", "red": "#c62828"}


# --------------------------------------------------------------------------- leaderboard tables
def _safe_cell(v):
    """Neutralise spreadsheet formula injection (cells starting with = + - @ are treated as formulas)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cell_value(row: dict, key: str, lang: str):
    v = row.get(key)
    if key == "recommendation":
        return ENUMS[lang]["rec"].get(v, v or "")
    if key == "max_severity":
        return ENUMS[lang]["sev"].get(v, v or "")
    if key == "hr_status":
        return ENUMS[lang]["hr"].get(v, v or "")
    if key in ("matched_skills", "missing_skills"):
        return ", ".join(str(s) for s in (v or []))
    if v is None:
        return ""
    return v


def _table(rows: list[dict], lang: str) -> tuple[list[str], list[list]]:
    head = [HEADERS[lang][k] for k in COLUMNS]
    body = [[_safe_cell(_cell_value(r, k, lang)) for k in COLUMNS] for r in rows]
    return head, body


def leaderboard_csv(rows: list[dict], lang: str = "en") -> bytes:
    """UTF-8 with BOM so Excel opens Arabic / Kurdish text correctly."""
    lang = norm_lang(lang)
    head, body = _table(rows, lang)
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(head)
    w.writerows(body)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def leaderboard_xlsx(rows: list[dict], lang: str = "en") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    lang = norm_lang(lang)
    head, body = _table(rows, lang)
    wb = Workbook()
    ws = wb.active
    ws.title = {"en": "Leaderboard", "ar": "الترتيب", "ckb": "ڕیزبەندی"}[lang]
    ws.append(head)
    for r in body:
        ws.append(r)

    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="E7E6E6")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.sheet_view.rightToLeft = lang in RTL_LANGS

    score_cols = [COLUMNS.index(k) + 1 for k in ("ai_score", "hr_score", "score")]
    for i, row in enumerate(rows, start=2):
        for key, col in zip(("ai_score", "hr_score", "score"), score_cols):
            band = score_band(row.get(key))
            if band:
                fill, font = _XL_COLORS[band]
                cell = ws.cell(row=i, column=col)
                cell.fill = PatternFill("solid", fgColor=fill)
                cell.font = Font(color=font, bold=(key == "score"))
                cell.alignment = Alignment(horizontal="center")

    for idx, _k in enumerate(COLUMNS, start=1):
        longest = max((len(str(ws.cell(row=r, column=idx).value or "")) for r in range(1, ws.max_row + 1)),
                      default=8)
        ws.column_dimensions[get_column_letter(idx)].width = max(8, min(60, longest + 3))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------- PDF report
def _e(v) -> str:
    return escape("" if v is None else str(v), quote=True).replace("\n", "<br/>")


def _fmt_num(v) -> str:
    if v is None:
        return "-"
    f = float(v)
    return str(int(f)) if f == int(f) else f"{f:.1f}"


def _list_html(items: list, none_label: str) -> str:
    items = [i for i in (items or []) if str(i).strip()]
    if not items:
        return f'<p class="muted">{_e(none_label)}</p>'
    return "".join(f'<p class="li">&#8226; {_e(i)}</p>' for i in items)


def _kv(pairs: list[tuple[str, object]]) -> str:
    return "".join(f'<p><b>{_e(k)}:</b> {_e(v)}</p>' for k, v in pairs)


def _score_cell(score, label: str, width: int) -> str:
    band = score_band(score)
    color = _HTML_COLORS.get(band, "#555555")
    return (f'<td class="card" style="width:{width}%"><p class="cap">{_e(label)}</p>'
            f'<p class="big" style="color:{color}">{_e(_fmt_num(score))}</p></td>')


def build_report_html(c: Candidate, lang: str) -> str:
    T = REPORT[lang]
    E = ENUMS[lang]
    a = c.analysis if isinstance(c.analysis, dict) else {}
    rtl = lang in RTL_LANGS
    rank, total = rank_info(c)

    rec = c.recommendation or a.get("recommendation")
    parts: list[str] = []
    parts.append(f'<h1>{_e(T["title"])}</h1>')
    meta = [(T["candidate"], candidate_name(c)), (T["job"], c.job.title if c.job else "-"),
            (T["current_title"], c.current_title or (a.get("candidate") or {}).get("current_title") or "-"),
            (T["years"], _fmt_num(c.total_years)),
            (T["date"], (c.analyzed_at or datetime.utcnow()).strftime("%Y-%m-%d"))]
    parts.append(_kv(meta))

    n_cards = 3 if c.hr_score is not None else 2
    w = 100 // n_cards
    cards = [_score_cell(c.effective_score, T["final"], w), _score_cell(c.ai_score, T["ai_score"], w)]
    if c.hr_score is not None:
        cards.append(_score_cell(c.hr_score, T["hr_score"], w))
    if rtl:        # MuPDF does not mirror table columns for dir=rtl
        cards.reverse()
    parts.append('<table class="cards"><tr>' + "".join(cards) + "</tr></table>")
    facts = [(T["recommendation"], E["rec"].get(rec, rec or "-")),
             (T["confidence"], _fmt_num(c.confidence)),
             (T["hr_status"], E["hr"].get(c.hr_status, c.hr_status))]
    if rank:
        facts.append((T["rank"], f"{rank}/{total}"))
    if c.hr_score is not None and c.hr_score_reason:
        facts.append((T["hr_reason"], c.hr_score_reason))
    parts.append('<p class="gap"></p>' + _kv(facts))

    sub = a.get("sub_scores") or {}
    if sub:
        rows = []
        for k in SCORE_KEYS:
            val = sub.get(k)
            color = _HTML_COLORS.get(score_band(val), "#555555")
            rows.append(f'<p><b>{_e(T["sub"][k])}:</b> '
                        f'<b style="color:{color}">{_e(_fmt_num(val))}</b></p>')
        parts.append(f'<h2>{_e(T["subscores"])}</h2>' + "".join(rows))

    if a.get("summary"):
        parts.append(f'<h2>{_e(T["summary"])}</h2><p>{_e(a["summary"])}</p>')
    parts.append(f'<h2>{_e(T["matched"])}</h2>{_list_html(a.get("matched_skills"), T["none"])}')
    parts.append(f'<h2>{_e(T["missing"])}</h2>{_list_html(a.get("missing_required_skills"), T["none"])}')
    parts.append(f'<h2>{_e(T["strengths"])}</h2>{_list_html(a.get("strengths"), T["none"])}')
    parts.append(f'<h2>{_e(T["weaknesses"])}</h2>{_list_html(a.get("weaknesses"), T["none"])}')

    mistakes = []
    for m in a.get("mistakes") or []:
        label = T["mis"].get(m.get("type"), m.get("type") or "")
        txt = f'{label}: {m.get("detail") or ""}'
        if m.get("location_in_cv"):
            txt += f' ({m["location_in_cv"]})'
        mistakes.append(txt)
    parts.append(f'<h2>{_e(T["mistakes"])}</h2>{_list_html(mistakes, T["none"])}')

    parts.append(f'<h2>{_e(T["red_flags"])}</h2>')
    flags = a.get("red_flags") or []
    if not flags:
        parts.append(f'<p class="muted">{_e(T["none"])}</p>')
    for f in flags:
        sev = E["sev"].get(f.get("severity"), f.get("severity") or "")
        parts.append(
            '<div class="flag">'
            f'<p class="flagtitle">{_e(T["cat"].get(f.get("category"), f.get("category") or ""))} '
            f'<span class="muted">- {_e(sev)}</span></p>'
            f'<p>{_e(f.get("detail"))}</p>'
            f'<p class="muted">{_e(T["evidence"])}:</p><p class="quote" dir="auto">{_e(f.get("evidence_quote"))}</p>'
            + (f'<p class="muted">{_e(T["question"])}:</p><p>{_e(f.get("suggested_interview_question"))}</p>'
               if f.get("suggested_interview_question") else "")
            + "</div>")

    if (c.notes or "").strip():
        parts.append(f'<h2>{_e(T["notes"])}</h2><p>{_e(c.notes)}</p>')
    parts.append(f'<p class="disc">{_e(T["disclaimer"])}</p>')

    css = """
    @font-face { font-family: vz; src: url(Vazirmatn-Regular.ttf); }
    @font-face { font-family: vz; font-weight: bold; src: url(Vazirmatn-Bold.ttf); }
    body { font-family: vz; font-size: 10pt; color: #222222; }
    h1 { font-size: 20pt; margin: 0 0 8pt 0; color: #0b3d66; }
    h2 { font-size: 12.5pt; margin: 12pt 0 3pt 0; color: #0b3d66; border-bottom: 1px solid #c8d3dc; }
    p { margin: 2pt 0; }
    .muted { color: #666666; font-size: 9pt; }
    table { width: 100%; }
    td { vertical-align: top; padding: 2pt 4pt; }
    .gap { margin: 4pt 0; }
    .li { margin: 1pt 0; }
    .cards td.card { border: 1px solid #c8d3dc; text-align: center; padding: 6pt; }
    .cap { font-size: 9pt; color: #555555; }
    .big { font-size: 24pt; font-weight: bold; }
    .flag { margin: 5pt 0; padding: 4pt; border: 1px solid #e0b4b4; background-color: #fdf5f5; }
    .flagtitle { font-weight: bold; color: #8a1c1c; }
    .quote { background-color: #f1f1f1; padding: 3pt; }
    .disc { margin-top: 14pt; font-size: 8.5pt; color: #666666; }
    """
    direction = "rtl" if rtl else "ltr"
    return (f'<html><body dir="{direction}" lang="{lang}">' + "".join(parts) + "</body></html>", css)


def candidate_pdf(c: Candidate, lang: str = "en") -> bytes:
    """Single-candidate PDF report (A4). Text direction/shaping handled by MuPDF's HTML engine."""
    import pymupdf

    lang = norm_lang(lang)
    html, css = build_report_html(c, lang)
    story = pymupdf.Story(html=html, user_css=css, archive=pymupdf.Archive(str(FONT_DIR)))
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    media = pymupdf.paper_rect("a4")
    where = media + (48, 48, -48, -56)
    more = 1
    guard = 0
    while more and guard < 60:
        dev = writer.begin_page(media)
        more, _filled = story.place(where)
        story.draw(dev)
        writer.end_page()
        guard += 1
    writer.close()

    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    try:
        n = doc.page_count
        for i, page in enumerate(doc, start=1):
            page.insert_text((media.width / 2 - 18, media.height - 30), f"{i} / {n}", fontsize=8,
                             color=(0.4, 0.4, 0.4))
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()
