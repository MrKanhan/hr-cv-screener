from __future__ import annotations

import csv
import io

import pymupdf
import pytest
from openpyxl import load_workbook

from app.services import export
from tests.helpers_routes import mk_candidate


@pytest.fixture()
def board(app, sample_job):
    mk_candidate(sample_job, "Alice Smith", ai=90, rec="strong_hire", matched=["Python", "Flask"], missing=[])
    mk_candidate(sample_job, "Bob", ai=65, rec="interview", severity=3)
    mk_candidate(sample_job, "Carol", ai=45, rec="maybe", hr=20, hr_status="rejected")
    mk_candidate(sample_job, "=HYPERLINK(\"http://evil\")", ai=10, rec="reject")
    mk_candidate(sample_job, "Queued", status="queued")
    return sample_job


def load(resp):
    return load_workbook(io.BytesIO(resp.data))


def test_xlsx_structure_and_colors(admin_client, board):
    r = admin_client.get(f"/api/jobs/{board.id}/export.xlsx?lang=en")
    assert r.status_code == 200
    assert r.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert "attachment" in r.headers["Content-Disposition"]
    ws = load(r).active
    header = [c.value for c in ws[1]]
    assert header[:3] == ["Rank", "Name", "Email"] and "Final score" in header
    assert all(c.font.bold for c in ws[1])
    assert ws.freeze_panes == "A2"
    assert not ws.sheet_view.rightToLeft
    assert ws.max_row == 1 + 4                                   # only done candidates
    col = {h: i + 1 for i, h in enumerate(header)}
    names = [ws.cell(row=i, column=col["Name"]).value for i in range(2, 6)]
    assert names[:3] == ["Alice Smith", "Bob", "Carol"] or names[0] == "Alice Smith"
    # formula injection is neutralised
    assert any(str(n).startswith("'=") for n in names)
    assert not any(str(n).startswith("=") for n in names)
    # score colours by band: Alice 90 green, Bob 65 blue, Carol final 20 red (AI 45 orange)
    def fill(row_name, column):
        row = next(i for i in range(2, 6) if ws.cell(row=i, column=col["Name"]).value == row_name)
        return ws.cell(row=row, column=col[column]).fill.fgColor.rgb[-6:]
    assert fill("Alice Smith", "Final score") == "C6EFCE"
    assert fill("Bob", "Final score") == "DDEBF7"
    assert fill("Carol", "AI score") == "FFE5CC"
    assert fill("Carol", "Final score") == "FFC7CE"
    assert ws.column_dimensions["B"].width >= 10


@pytest.mark.parametrize("lang,rtl,rank_header", [("en", False, "Rank"), ("ar", True, "الترتيب"), ("ckb", True, "ڕیزبەندی")])
def test_xlsx_rtl_and_translated_headers(admin_client, board, lang, rtl, rank_header):
    ws = load(admin_client.get(f"/api/jobs/{board.id}/export.xlsx?lang={lang}")).active
    assert bool(ws.sheet_view.rightToLeft) is rtl
    assert ws["A1"].value == rank_header
    assert len({c.value for c in ws[1]}) == len(list(ws[1]))      # all headers distinct


def test_xlsx_translates_enum_values(admin_client, board):
    ws = load(admin_client.get(f"/api/jobs/{board.id}/export.xlsx?lang=ar")).active
    values = {ws.cell(row=i, column=j).value for i in range(2, ws.max_row + 1) for j in range(1, ws.max_column + 1)}
    assert "توظيف قوي" in values and "مرفوض" in values


def test_xlsx_uses_leaderboard_filters(admin_client, board):
    ws = load(admin_client.get(f"/api/jobs/{board.id}/export.xlsx?min_score=60")).active
    assert ws.max_row == 1 + 2
    assert admin_client.get(f"/api/jobs/{board.id}/export.xlsx?min_score=zzz").status_code == 400
    assert admin_client.get("/api/jobs/999/export.xlsx").status_code == 404


def test_csv_bom_and_arabic_header(admin_client, board):
    r = admin_client.get(f"/api/jobs/{board.id}/export.csv?lang=ar")
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert r.data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))
    assert rows[0][0] == "الترتيب" and rows[0][1] == "الاسم"
    assert len(rows) == 1 + 4 and rows[1][1] == "Alice Smith"
    assert any(row[1].startswith("'=") for row in rows[1:])


def test_csv_default_language_english_and_kurdish(admin_client, board):
    rows = list(csv.reader(io.StringIO(admin_client.get(f"/api/jobs/{board.id}/export.csv").data.decode("utf-8-sig"))))
    assert rows[0][0] == "Rank"
    rows = list(csv.reader(io.StringIO(admin_client.get(f"/api/jobs/{board.id}/export.csv?lang=ckb").data.decode("utf-8-sig"))))
    assert rows[0][0] == "ڕیزبەندی"


def test_header_dicts_are_complete():
    for lang in ("en", "ar", "ckb"):
        assert set(export.HEADERS[lang]) == set(export.COLUMNS)
        for kind, keys in (("rec", 4), ("sev", 4), ("hr", 4)):
            assert len(export.ENUMS[lang][kind]) == keys
    assert set(export.REPORT["en"]) == set(export.REPORT["ar"]) == set(export.REPORT["ckb"])
    for lang in ("en", "ar", "ckb"):
        assert len(export.REPORT[lang]["cat"]) == 7 and len(export.REPORT[lang]["mis"]) == 5


@pytest.mark.parametrize("lang", ["en", "ar", "ckb"])
def test_pdf_report(app, board, lang):
    from app.models import Candidate
    c = Candidate.query.filter_by(full_name="Alice Smith").one()
    data = export.candidate_pdf(c, lang)
    assert data.startswith(b"%PDF")
    doc = pymupdf.open(stream=data, filetype="pdf")
    assert doc.page_count >= 1
    text = doc[0].get_text()
    assert "Alice Smith" in text and "Python" in text
    # fonts embedded (Arabic/Kurdish glyphs need them)
    assert any("Vazirmatn" in f[3] for p in doc for f in p.get_fonts())


def test_pdf_report_escapes_html_and_handles_long_content(app, sample_job):
    c = mk_candidate(sample_job, "<b>Bold</b> & <script>x</script>", ai=50,
                     notes="line1\nline2 " + "long " * 2000)
    c.analysis = dict(c.analysis, strengths=["s" * 50] * 120, summary="<i>sum</i>")
    from app.extensions import db
    db.session.commit()
    data = export.candidate_pdf(c, "en")
    doc = pymupdf.open(stream=data, filetype="pdf")
    assert doc.page_count >= 2
    text = "".join(p.get_text() for p in doc)
    assert "<b>Bold</b>" in text and "<script>" in text and "<i>sum</i>" in text


def test_pdf_report_unknown_lang_falls_back_to_english(app, sample_job):
    c = mk_candidate(sample_job, "Zed", ai=50)
    doc = pymupdf.open(stream=export.candidate_pdf(c, "xx"), filetype="pdf")
    assert "Candidate evaluation report" in doc[0].get_text()
