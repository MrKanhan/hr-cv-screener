"""Deterministic generator for the fictional sample CVs and the sample job.

Everything here is FAKE: names, companies, e-mail addresses (example.com / example.org) and phone numbers.
No date of birth, marital status, religion, nationality or photo is ever included.

Usage:
    python samples/make_samples.py                # (re)writes the files next to this script
    python samples/make_samples.py --out some/dir # writes into another directory

Outputs (see samples/README.md for the deliberately planted issues):
    sample_job.json, cv_en_strong.pdf, cv_ar_average.docx, cv_ckb_scanned.png, cv_en_scanned.jpg
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import sys
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FONT_DIR = ROOT / "app" / "static" / "fonts" / "ttf"

PNG_MAX_BYTES = 1_500_000
FIXED_DT = dt.datetime(2026, 1, 15, 9, 0, 0)

# --------------------------------------------------------------------------------------------------
# Sample job
# --------------------------------------------------------------------------------------------------
SAMPLE_JOB = {
    "title": "Backend Python Developer",
    "department": "Engineering",
    "location": "Erbil",
    "employment_type": "full_time",
    "required_years": 3,
    "required_skills": ["Python", "Flask", "SQL", "REST APIs", "Git"],
    "nice_skills": ["Docker", "Linux", "PostgreSQL"],
    "education_req": "bachelor",
    "languages_req": ["English", "Kurdish"],
    "description": (
        "We are looking for a Backend Python Developer to join our small engineering team in Erbil. "
        "You will design, build and maintain the web services behind our customer portal and our mobile "
        "applications, working closely with front-end developers, QA engineers and the product owner.\n\n"
        "Responsibilities:\n"
        "- Design and implement REST APIs with Python and Flask.\n"
        "- Model data and write efficient SQL queries; own database migrations.\n"
        "- Write automated tests, take part in code reviews and keep the code base clean and documented.\n"
        "- Use Git and a pull-request workflow; help improve our CI pipeline.\n"
        "- Investigate production issues, monitor performance and fix bugs quickly.\n\n"
        "Requirements:\n"
        "- At least 3 years of professional experience building backend services with Python.\n"
        "- Solid knowledge of Flask, SQL databases, REST API design and Git.\n"
        "- A bachelor's degree in computer science, software engineering or a related field.\n"
        "- Good written and spoken English, plus Kurdish or Arabic for day-to-day work with the team.\n\n"
        "Nice to have: Docker, Linux administration and PostgreSQL. We offer a friendly team, flexible "
        "hours and room to grow."
    ),
    "weights": {"skills": 40, "experience": 25, "education": 15, "languages": 10, "cv_quality": 10},
}


def write_job(out_dir: Path) -> Path:
    path = out_dir / "sample_job.json"
    path.write_text(json.dumps(SAMPLE_JOB, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------------------
# 1. English strong CV (text-layer PDF, reportlab)
# --------------------------------------------------------------------------------------------------
def build_en_strong(path: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    name = ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=22, leading=26, alignment=TA_LEFT)
    sub = ParagraphStyle("sub", fontName="Helvetica", fontSize=11, leading=14, textColor=colors.HexColor("#333333"))
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9.6, leading=12.6)
    head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=11, leading=14, spaceBefore=9, spaceAfter=1,
                          textColor=colors.HexColor("#1f3a5f"))
    role = ParagraphStyle("role", fontName="Helvetica-Bold", fontSize=10, leading=13)
    dates = ParagraphStyle("dates", fontName="Helvetica-Oblique", fontSize=9.6, leading=13, alignment=2)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2, spaceAfter=1)

    story = [
        Paragraph("Dilan Rashid Ahmed", name),
        Paragraph("Senior Backend Developer (Python / Flask)", sub),
        Spacer(1, 3),
        Paragraph("Erbil, Iraq | dilan.rashid@example.com | +964 750 000 1234", body),
    ]

    def section(title: str) -> None:
        story.append(Paragraph(title.upper(), head))
        story.append(HRFlowable(width="100%", thickness=0.7, color=colors.HexColor("#1f3a5f"), spaceAfter=3))

    def job(title: str, company: str, period: str, bullets: list[str]) -> None:
        t = Table([[Paragraph(f"{title} - {company}", role), Paragraph(period, dates)]],
                  colWidths=[124 * mm, 50 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        story.append(t)
        for b in bullets:
            story.append(Paragraph(b, bullet, bulletText="•"))

    section("Professional Summary")
    story.append(Paragraph(
        "Backend developer with 7 years of experience designing and running Python/Flask services and REST APIs "
        "for fintech and logistics products. Comfortable owning a feature from database schema to production "
        "monitoring, mentoring junior developers and keeping test coverage high.", body))

    section("Professional Experience")
    job("Senior Backend Developer", "Zagros Digital Solutions, Erbil", "Jan 2022 - Present", [
        "Lead the design of a Flask/PostgreSQL order-management API serving 40,000 daily requests with a 99.9% uptime.",
        "Cut average API response time by 45% by adding query indexes, Redis caching and pagination.",
        "Introduced pytest, GitHub Actions CI and Docker-based deployments; coverage rose from 35% to 85%.",
        "Mentor three junior developers and run weekly code-review sessions.",
    ])
    job("Backend Developer", "Qalat Software House, Erbil", "Jun 2020 - Dec 2021", [
        "Built and documented 25+ REST endpoints in Flask for a mobile banking companion app.",
        "Migrated a legacy MySQL schema to PostgreSQL with zero downtime using Alembic migrations.",
        "Automated nightly reports with Celery workers, saving the finance team 10 hours per week.",
    ])
    job("Junior Python Developer", "Nawroz Tech Services, Erbil", "Sep 2019 - May 2020", [
        "Developed internal tools in Python and SQL, and fixed 120+ reported bugs.",
        "Wrote the team's first unit-test suite and set up the Git branching workflow.",
    ])

    section("Education")
    t = Table([[Paragraph("B.Sc. Computer Science - University of Example, Erbil", role),
                Paragraph("2015 - 2019", dates)]], colWidths=[124 * mm, 50 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(t)

    section("Technical Skills")
    story.append(Paragraph("<b>Languages and frameworks:</b> Python, Flask, SQLAlchemy, Celery, pytest, JavaScript", body))
    story.append(Paragraph("<b>Data and infrastructure:</b> SQL, PostgreSQL, MySQL, Redis, Docker, Linux, GitHub Actions", body))
    story.append(Paragraph("<b>Practices:</b> REST API design, Git, code review, TDD, agile / Scrum", body))

    section("Languages")
    story.append(Paragraph("Kurdish (Sorani) - native | English - fluent | Arabic - professional working proficiency", body))

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=15 * mm, bottomMargin=14 * mm, title="Dilan Rashid Ahmed - CV",
                            author="Dilan Rashid Ahmed", invariant=1)
    doc.build(story)

    with pymupdf.open(path) as d:
        assert d.page_count == 1, f"cv_en_strong.pdf must be 1 page, got {d.page_count}"
    return path


# --------------------------------------------------------------------------------------------------
# 2. Arabic average CV (DOCX, RTL, one table)
# --------------------------------------------------------------------------------------------------
_PPR_AFTER_BIDI = ("w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
                   "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
                   "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
                   "w:pPrChange")


def _insert_before(parent, new, successors: tuple[str, ...]) -> None:
    from docx.oxml.ns import qn
    for child in parent:
        if child.tag in {qn(s) for s in successors}:
            child.addprevious(new)
            return
    parent.append(new)


def _set_bidi(paragraph) -> None:
    from docx.oxml import OxmlElement
    pPr = paragraph._p.get_or_add_pPr()
    _insert_before(pPr, OxmlElement("w:bidi"), _PPR_AFTER_BIDI)


def _rtl_run(paragraph, text: str, *, size: float = 11, bold: bool = False, color: str | None = None,
             font: str = "Arial") -> None:
    """Add a run with complex-script (RTL) properties written in schema order."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    run = paragraph.add_run(text)
    rPr = run._r.get_or_add_rPr()
    for child in list(rPr):
        rPr.remove(child)
    rfonts = OxmlElement("w:rFonts")
    for attr in ("ascii", "hAnsi", "cs"):
        rfonts.set(qn(f"w:{attr}"), font)
    rPr.append(rfonts)
    if bold:
        rPr.append(OxmlElement("w:b"))
        rPr.append(OxmlElement("w:bCs"))
    if color:
        c = OxmlElement("w:color")
        c.set(qn("w:val"), color)
        rPr.append(c)
    for tag in ("w:sz", "w:szCs"):
        el = OxmlElement(tag)
        el.set(qn("w:val"), str(int(size * 2)))
        rPr.append(el)
    rPr.append(OxmlElement("w:rtl"))


def build_ar_average(path: Path) -> Path:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.0)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    _insert_before(sec._sectPr, OxmlElement("w:bidi"), ("w:rtlGutter", "w:docGrid"))

    def para(text: str = "", *, size: float = 11, bold: bool = False, color: str | None = None,
             before: float = 0, after: float = 2, bullet: bool = False):
        p = doc.add_paragraph()
        _set_bidi(p)
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        if bullet:
            p.paragraph_format.right_indent = Cm(0.5)
            text = "• " + text
        if text:
            _rtl_run(p, text, size=size, bold=bold, color=color)
        return p

    def heading(text: str):
        p = para(text, size=13, bold=True, color="1F3A5F", before=8, after=3)
        pPr = p._p.get_or_add_pPr()
        pbdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "1F3A5F")):
            bottom.set(f"{{http://schemas.openxmlformats.org/wordprocessingml/2006/main}}{k}", v)
        pbdr.append(bottom)
        # pBdr sits before w:bidi in the schema sequence
        _insert_before(pPr, pbdr, ("w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
                                   "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
                                   "w:bidi"))

    para("ياسر محمود العلي", size=22, bold=True, after=0)
    para("مطوّر برمجيات", size=13, color="333333", after=2)
    para("البريد الإلكتروني: yaser.alali@example.org  |  الهاتف: +964 770 000 5678  |  أربيل، العراق", size=10.5, after=4)

    heading("الملخص المهني")
    para("مطوّر برمجيات يعمل في بناء تطبيقات الويب وأنظمة قواعد البيانات، ولديه خبرة عملية في لغتي Python وPHP "
         "وفي إدارة قواعد البيانات. يسعى إلى تطوير مهاراته في بناء الخدمات الخلفية وتصميم واجهات REST.")

    heading("الخبرة العملية")

    def job(title: str, period: str, bullets: list[str]) -> None:
        para(title, bold=True, before=3, after=0)
        para(period, size=10.5, color="444444", after=1)
        for b in bullets:
            para(b, size=10.5, bullet=True, after=1)

    job("فني دعم تقني - شركة المدار للحلول التقنية، أربيل", "كانون الثاني 2019 - آذار 2021", [
        "دعم المستخدمين وصيانة الأجهزة والشبكات الداخلية للشركة.",
        "كتابة نصوص برمجية بسيطة بلغة Python لأتمتة النسخ الاحتياطي اليومي.",
    ])
    job("مطوّر ويب - مؤسسة النخيل للبرمجيات، أربيل", "تشرين الأول ٢٠٢٠ - كانون الأول ٢٠٢٢", [
        "تطوير نظام لإدارة الطلبات باستخدام PHP وLaravel وقاعدة بيانات MySQL.",
        "تحسين استعلامات SQL مما قلّل زمن تحميل التقارير بنحو 30%.",
    ])
    job("مطوّر Python - شركة الرافدين الرقمية، أربيل", "كانون الثاني 2023 - حتى الآن", [
        "بناء خدمات خلفية باستخدام إطار Django وتوثيق واجهات REST للتطبيقات.",
        "المشاركة في مراجعة الشيفرة وكتابة اختبارات وحدة أساسية باستخدام Git للتعاون.",
    ])

    heading("التعليم")
    para("بكالوريوس علوم الحاسوب - جامعة المثال، أربيل", bold=True, after=0)
    para("2014 - 2018", size=10.5, color="444444")

    heading("المهارات واللغات")
    rows = [
        ("المجال", "التفاصيل"),
        ("لغات البرمجة", "Python (جيد)، PHP (جيد جداً)، JavaScript (متوسط)"),
        ("أطر العمل", "Django، Laravel"),
        ("قواعد البيانات", "MySQL، SQLite، SQL"),
        ("الأدوات", "Git، Linux (أساسي)، Docker (مبتدئ)"),
        ("اللغات", "العربية (لغة أم)، الإنجليزية (جيد جداً)، الكردية (متوسط)"),
    ]
    table = doc.add_table(rows=len(rows), cols=2)
    table.style = "Table Grid"
    tblPr = table._tbl.tblPr
    _insert_before(tblPr, OxmlElement("w:bidiVisual"),
                   ("w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing",
                    "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"))
    for r, (a, b) in enumerate(rows):
        for c, text in enumerate((a, b)):
            cell = table.cell(r, c)
            cell.width = Cm(4.0) if c == 0 else Cm(13.0)
            p = cell.paragraphs[0]
            _set_bidi(p)
            _rtl_run(p, text, size=10.5, bold=(r == 0 or c == 0))

    cp = doc.core_properties
    cp.author = "Sample CV generator"
    cp.last_modified_by = "Sample CV generator"
    cp.title = "Sample CV (Arabic)"
    cp.created = FIXED_DT
    cp.modified = FIXED_DT
    cp.revision = 1
    doc.save(str(path))
    return path


# --------------------------------------------------------------------------------------------------
# HTML rendering (PyMuPDF Story) + scan simulation
# --------------------------------------------------------------------------------------------------
CSS_BASE = """
@font-face {font-family: vz; src: url(Vazirmatn-Regular.ttf);}
@font-face {font-family: vz; font-weight: bold; src: url(Vazirmatn-Bold.ttf);}
body {font-family: vz; font-size: 10.5pt; color: #111111;}
h1 {font-size: 22pt; margin: 0 0 1pt 0;}
h2 {font-size: 12.5pt; margin: 10pt 0 4pt 0; color: #1f3a5f; border-bottom: 1px solid #1f3a5f;}
p {margin: 0 0 3pt 0;}
.sub {font-size: 12pt; color: #333333;}
.role {font-weight: bold; margin-top: 4pt;}
.date {color: #444444;}
"""


def render_html_to_page(html: str, css: str = CSS_BASE) -> pymupdf.Document:
    """Lay out one A4 page of HTML (fonts from the Vazirmatn files) and make sure nothing was shrunk/cut."""
    archive = pymupdf.Archive(str(FONT_DIR))
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    spare, scale = page.insert_htmlbox(pymupdf.Rect(42, 38, 553, 806), html, css=css, archive=archive)
    if spare < 0 or scale != 1:
        raise RuntimeError(f"HTML content does not fit on one page (spare={spare}, scale={scale})")
    return doc


def page_to_image(doc: pymupdf.Document, dpi: int = 200) -> Image.Image:
    pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def simulate_scan(img: Image.Image, *, angle: float, seed: int, blur: float = 0.8, paper: float = 0.93,
                  noise_sigma: float = 2.0, specks: int = 700, tint: tuple[float, float, float] = (1.0, 1.0, 1.0),
                  jpeg_quality: int | None = 78) -> Image.Image:
    """Make a clean render look like a flatbed scan: skew, grey uneven paper, blur, noise, specks, JPEG artefacts."""
    rng = np.random.default_rng(seed)
    w, h = img.size
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=(255, 255, 255))

    # low-frequency illumination: uneven paper + vignette at the edges (scanner lid shadow)
    low = rng.normal(0.0, 1.0, (h // 120 + 2, w // 120 + 2)).astype(np.float32)
    low = np.asarray(Image.fromarray(low, mode="F").resize((w, h), Image.BICUBIC))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    edge = np.minimum.reduce([xx / w, 1 - xx / w, yy / h, 1 - yy / h])
    vignette = 1.0 - 0.10 * np.clip(1.0 - edge / 0.06, 0.0, 1.0) ** 2
    illum = (paper + 0.012 * low) * vignette

    arr = np.asarray(img, dtype=np.float32) / 255.0
    arr *= illum[..., None] * np.array(tint, dtype=np.float32)[None, None, :]
    out = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8), "RGB")
    out = out.filter(ImageFilter.GaussianBlur(radius=blur))

    arr = np.asarray(out, dtype=np.float32)
    arr += rng.normal(0.0, noise_sigma, (h, w, 1)).astype(np.float32)          # luminance noise
    ys = rng.integers(0, h - 2, specks)
    xs = rng.integers(0, w - 2, specks)
    depth = rng.uniform(25, 70, specks).astype(np.float32)
    for y, x, d in zip(ys, xs, depth):                                          # dust specks
        arr[y:y + 2, x:x + 2, :] -= d
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")

    if jpeg_quality:                                                            # JPEG-like artefacts
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=jpeg_quality)
        buf.seek(0)
        out = Image.open(buf).convert("RGB")
    return out


# --------------------------------------------------------------------------------------------------
# 3. Kurdish Sorani CV (scanned PNG)
# --------------------------------------------------------------------------------------------------
CKB_HTML = """
<body dir="rtl">
<h1>ڕێبوار ئەحمەد کەریم</h1>
<p class="sub">گەشەپێدەری باکئێند</p>
<p>ئیمەیڵ: <span dir="ltr">rebwar.karim@example.com</span> &nbsp;|&nbsp; تەلەفۆن: &#8206;+964 750 000 3456&#8206; &nbsp;|&nbsp; هەولێر، عێراق</p>

<h2>کورتەی پیشەیی</h2>
<p>گەشەپێدەری نەرمەکاڵا کە زیاتر لە ٦ ساڵ ئەزموونی هەیە لە دروستکردنی ئەپی وێب و API بە زمانی Python. شارەزایی باشی هەیە لە کارکردن لەگەڵ بنکەدراو و کاری تیمی، و حەز بە فێربوونی تەکنەلۆژیای نوێ دەکات.</p>

<h2>ئەزموونی کار</h2>
<p class="role">گەشەپێدەری باکئێند - ستۆدیۆی نموونەی نەرمەکاڵا، سلێمانی</p>
<p class="date">نیسان 2022 - ئێستا</p>
<p>• دروستکردنی REST API بە Flask و PostgreSQL بۆ ئەپی مۆبایل و ماڵپەڕی کڕیاران.</p>
<p>• نووسینی تێستی ئۆتۆماتیک بە pytest و کەمکردنەوەی هەڵەکان لە بەرهەمهێناندا بە نزیکەی ٢٥٪.</p>
<p>• ڕێکخستنی Docker و Git بۆ ئاسانکردنی بڵاوکردنەوەی کارەکان.</p>

<p class="role">گەشەپێدەری وێب - کۆمپانیای نموونەی تەکنەلۆژیا، هەولێر</p>
<p class="date">ئەیلوول ۲۰۱۹ - ئایار ۲۰۲۱</p>
<p>• دروستکردنی سیستەمێکی ناوخۆیی بۆ بەڕێوەبردنی کڕیاران بە Django و MySQL.</p>
<p>• باشترکردنی خێرایی پرسیارەکانی بنکەدراو بە ئیندێکس و ڕێکخستنەوەی SQL.</p>

<h2>خوێندن</h2>
<p class="role">بەکالۆریۆس لە زانستی کۆمپیوتەر - زانکۆی نموونە، هەولێر</p>
<p class="date">2015 - 2019</p>

<h2>شارەزایی تەکنیکی</h2>
<p>ئامرازەکان: <span dir="ltr">Pyhton, Flask, Django, SQL, MySQL, PostgreSQL, Git, Dcoker, REST API</span></p>

<h2>زمانەکان</h2>
<p>• کوردی (سۆرانی) - زمانی دایک</p>
<p>• ئینگلیزی - باش</p>
<p>• عەرەبی - ناوەند</p>
</body>
"""


def build_ckb_scanned(path: Path) -> Path:
    doc = render_html_to_page(CKB_HTML)
    img = simulate_scan(page_to_image(doc, 200), angle=1.1, seed=2024, blur=0.9, paper=0.94,
                        noise_sigma=1.5, specks=500, jpeg_quality=80)
    img = img.convert("L")
    img.save(path, "PNG", optimize=True)
    size = path.stat().st_size
    if size >= PNG_MAX_BYTES:
        raise RuntimeError(f"{path.name} is {size} bytes (limit {PNG_MAX_BYTES})")
    return path


# --------------------------------------------------------------------------------------------------
# 4. English weak CV (scanned JPG)
# --------------------------------------------------------------------------------------------------
EN_WEAK_HTML = """
<body dir="ltr">
<h1>Omar Khalil</h1>
<p class="sub">Senior Lead Engineer</p>
<p>Erbil, Iraq &nbsp;|&nbsp; omar.k@@example.com &nbsp;|&nbsp; +964 750 000 9876</p>

<h2>Profile</h2>
<p>Results-driven Senior Lead Engineer with 10 years of experience in software development, cloud computing and artificial intelligence. Proven leader who delivers world-class solutions.</p>

<h2>Experience</h2>
<p class="role">Senior Lead Engineer - Bright Horizon Tech, Erbil</p>
<p class="date">Apr 2025 - Sep 2026</p>
<p>&bull; Maintained the company website built with WordPress, HTML and CSS.</p>
<p>&bull; Wrote small Python scripts to automate Excel reports.</p>
<p>&bull; Responsible for the overall architecture of all company systems.</p>

<p class="role">Junior Developer Intern - Example Soft, Erbil</p>
<p class="date">Jan 2025 - Mar 2025</p>
<p>&bull; Helped with HTML pages and fixed simple bugs.</p>
<p>&bull; Learned basic Python and SQL.</p>

<h2>Education</h2>
<p class="role">B.Sc. Information Technology - University of Example</p>
<p class="date">2020 - 2024</p>

<h2>Skills</h2>
<p>Python, Django, Kubernetes, AWS, Machine Learning, Deep Learning, Docker, Java, React, Terraform, Microservices, Blockchain</p>

<h2>Languages</h2>
<p>English, Arabic</p>
</body>
"""


def build_en_scanned(path: Path) -> Path:
    doc = render_html_to_page(EN_WEAK_HTML)
    img = simulate_scan(page_to_image(doc, 200), angle=-1.0, seed=4242, blur=0.8, paper=0.95,
                        noise_sigma=2.5, specks=600, tint=(1.0, 0.985, 0.955), jpeg_quality=None)
    img.save(path, "JPEG", quality=72, optimize=True)
    return path


# --------------------------------------------------------------------------------------------------
def build_all(out_dir: str | Path | None = None) -> dict[str, Path]:
    out = Path(out_dir) if out_dir else HERE
    out.mkdir(parents=True, exist_ok=True)
    return {
        "job": write_job(out),
        "cv_en_strong": build_en_strong(out / "cv_en_strong.pdf"),
        "cv_ar_average": build_ar_average(out / "cv_ar_average.docx"),
        "cv_ckb_scanned": build_ckb_scanned(out / "cv_ckb_scanned.png"),
        "cv_en_scanned": build_en_scanned(out / "cv_en_scanned.jpg"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(HERE), help="output directory (default: the samples folder)")
    args = ap.parse_args(argv)
    for key, p in build_all(args.out).items():
        print(f"{key:16s} {p}  ({p.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
