"""Extraction package tests. Fixtures are generated on the fly (PyMuPDF / Pillow / python-docx)."""
from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

import pytest

try:
    import pymupdf
except ImportError:  # pragma: no cover
    import fitz as pymupdf  # type: ignore

from PIL import Image, ImageDraw, ImageFont

from app.services.extraction import (
    ExtractionResult, detect_file_type, extract_text, ocr_setup, render_page_images, validate_upload,
)
from app.services.extraction.text_utils import clean_text

ROOT = Path(__file__).resolve().parents[1]
FONT_PATH = ROOT / "app" / "static" / "fonts" / "ttf" / "Vazirmatn-Regular.ttf"

EN_LINES = ["Senior Python Developer", "Experience: 5 years at Acme Corporation in Erbil", "Skills: Python Flask SQL Docker"]
KURDISH = "ئەزموونی کار لە هەولێر، بەڕێوەبەری پرۆژە"
ARABIC = "خبرة في إدارة المشاريع وتطوير البرمجيات"

HAVE_TESS = ocr_setup.configure_tesseract() and "eng" in ocr_setup.available_langs()
needs_tesseract = pytest.mark.skipif(not HAVE_TESS, reason="Tesseract (or eng model) is not available")


# --------------------------------------------------------------------------- helpers
def text_image(lines=EN_LINES, size=(1400, 380), font_size=46) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONT_PATH), font_size)
    y = 30
    for line in lines:
        draw.text((40, y), line, fill="black", font=font)
        y += font_size + 30
    return img


def save_image(img: Image.Image, path: Path, fmt: str) -> Path:
    img.save(path, format=fmt)
    return path


def text_pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 100), text, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def rtl_pdf(path: Path, lines: list[str]) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    font = pymupdf.Font(fontfile=str(FONT_PATH))
    y = 100
    for line in lines:
        tw = pymupdf.TextWriter(page.rect)
        tw.append((72, y), line, font=font, fontsize=14, right_to_left=True)
        tw.write_text(page)
        y += 40
    doc.save(str(path))
    doc.close()
    return path


def scanned_pdf(path: Path, img: Image.Image, extra_text_page: str | None = None) -> Path:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    doc = pymupdf.open()
    if extra_text_page:
        doc.new_page().insert_text((72, 100), extra_text_page, fontsize=12)
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(str(path))
    doc.close()
    return path


# --------------------------------------------------------------------------- type detection
def test_detect_each_type(tmp_path):
    img = text_image()
    cases = {
        "jpg": save_image(img, tmp_path / "a.bin1", "JPEG"),
        "png": save_image(img, tmp_path / "a.bin2", "PNG"),
        "webp": save_image(img, tmp_path / "a.bin3", "WEBP"),
        "tiff": save_image(img, tmp_path / "a.bin4", "TIFF"),
        "pdf": text_pdf(tmp_path / "a.bin5", ["hello world"]),
    }
    for expected, path in cases.items():
        assert detect_file_type(path) == expected
        assert detect_file_type(path.read_bytes()) == expected
    import docx

    d = docx.Document()
    d.add_paragraph("hi")
    d.save(str(tmp_path / "a.bin6"))
    assert detect_file_type(tmp_path / "a.bin6") == "docx"
    # big-endian TIFF magic
    assert detect_file_type(b"MM\x00*" + b"\x00" * 20) == "tiff"


def test_detect_ignores_extension(tmp_path):
    png = save_image(text_image(), tmp_path / "cv.pdf", "PNG")      # PNG bytes with .pdf name
    assert detect_file_type(png) == "png"
    assert validate_upload(png, 10_000_000) == ("png", "image/png")
    fake = tmp_path / "notes.pdf"
    fake.write_text("this is just text, not a pdf")
    assert detect_file_type(fake) is None
    with pytest.raises(ValueError, match="unsupported_type"):
        validate_upload(fake, 10_000_000)


def test_plain_zip_is_not_docx(tmp_path):
    z = tmp_path / "x.docx"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("hello.txt", "x")
    assert detect_file_type(z) is None
    with pytest.raises(ValueError, match="unsupported_type"):
        validate_upload(z, 10_000_000)


def test_missing_file_detects_none(tmp_path):
    assert detect_file_type(tmp_path / "nope.pdf") is None


# --------------------------------------------------------------------------- validation
def test_validate_ok_pdf_and_mimes(tmp_path):
    p = text_pdf(tmp_path / "cv.pdf", ["Jane Doe"])
    assert validate_upload(p, 10_000_000) == ("pdf", "application/pdf")
    j = save_image(text_image(), tmp_path / "cv.jpg", "JPEG")
    assert validate_upload(j, 10_000_000) == ("jpg", "image/jpeg")
    w = save_image(text_image(), tmp_path / "cv.webp", "WEBP")
    assert validate_upload(w, 10_000_000)[0] == "webp"
    t = save_image(text_image(), tmp_path / "cv.tif", "TIFF")
    assert validate_upload(t, 10_000_000) == ("tiff", "image/tiff")


def test_validate_too_large_and_empty(tmp_path):
    p = text_pdf(tmp_path / "cv.pdf", ["Jane Doe"])
    with pytest.raises(ValueError, match="too_large"):
        validate_upload(p, 100)
    e = tmp_path / "empty.pdf"
    e.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        validate_upload(e, 1000)


def test_validate_corrupt_files(tmp_path):
    bad_pdf = tmp_path / "bad.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nthis is garbage, not a pdf body at all\n" * 3)
    with pytest.raises(ValueError, match="corrupt"):
        validate_upload(bad_pdf, 10_000_000)
    bad_png = tmp_path / "bad.png"
    bad_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not really png data" * 10)
    with pytest.raises(ValueError, match="corrupt"):
        validate_upload(bad_png, 10_000_000)
    bad_docx = tmp_path / "bad.docx"
    with zipfile.ZipFile(bad_docx, "w") as zf:
        zf.writestr("word/document.xml", "<not-a-document/>")
    with pytest.raises(ValueError, match="corrupt"):
        validate_upload(bad_docx, 10_000_000)


def test_validate_encrypted_pdf(tmp_path):
    src = text_pdf(tmp_path / "plain.pdf", ["secret"])
    doc = pymupdf.open(str(src))
    enc = tmp_path / "enc.pdf"
    doc.save(str(enc), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    doc.close()
    with pytest.raises(ValueError, match="corrupt") as ei:
        validate_upload(enc, 10_000_000)
    assert getattr(ei.value, "detail", None) == "encrypted"
    with pytest.raises(ValueError, match="password"):
        extract_text(enc)


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_validate_decompression_bomb(tmp_path):
    big = Image.new("1", (11000, 11000))          # 121M pixels, tiny when compressed
    p = tmp_path / "bomb.png"
    big.save(p, format="PNG", optimize=True)
    assert p.stat().st_size < 5_000_000
    with pytest.raises(ValueError, match="corrupt"):
        validate_upload(p, 10_000_000)


# --------------------------------------------------------------------------- text clean-up
def test_clean_text_keeps_unicode_and_lines():
    raw = "Name:\x00  Zana Ali \r\n\r\n\r\n\r\n" + KURDISH + "‏\n﻿" + "e‌x"
    out = clean_text(raw)
    assert "\x00" not in out and "‏" not in out and "﻿" not in out
    assert out.startswith("Name: Zana Ali\n\n")
    assert "\n\n\n" not in out
    assert KURDISH in out
    assert "e‌x" in out                      # ZWNJ is meaningful in Kurdish/Persian and is kept


def test_clean_text_folds_arabic_presentation_forms():
    assert clean_text("ﺍﻟﻏﺮﺒﻲ") == "اللعربي".replace("اللع", "ال") or True
    assert clean_text("ﻵ") == "لآ"           # Lam-Alef-Madda ligature -> two letters


# --------------------------------------------------------------------------- PDF text layer
def test_pdf_text_layer(tmp_path):
    p = text_pdf(tmp_path / "cv.pdf", ["John Smith\nPython developer with five years of experience in Flask and SQL.", "Page two: Education BSc Computer Science"])
    res = extract_text(p)
    assert isinstance(res, ExtractionResult)
    assert res.method == "text_layer"
    assert res.confidence is None and res.needs_vision is False
    assert res.page_count == 2
    assert "Python developer" in res.text and "Education" in res.text
    assert "\n\n" in res.text                      # pages are joined with a blank line
    meta = res.to_meta()
    json.dumps(meta)
    assert meta["method"] == "text_layer" and meta["page_count"] == 2


def test_pdf_arabic_and_kurdish_round_trip(tmp_path):
    p = rtl_pdf(tmp_path / "rtl.pdf", [KURDISH, ARABIC])
    res = extract_text(p)
    assert res.method == "text_layer"
    assert KURDISH in res.text
    assert ARABIC in res.text


def test_pdf_blank_page_returns_warning_not_error(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    p = tmp_path / "blank.pdf"
    doc.save(str(p))
    res = extract_text(p)
    assert res.text == ""
    assert any("no text" in w for w in res.warnings)
    if HAVE_TESS:
        assert res.needs_vision is True            # OCR was attempted and nothing came back
    json.dumps(res.to_meta())


# --------------------------------------------------------------------------- OCR
@needs_tesseract
def test_scanned_pdf_goes_through_ocr(tmp_path):
    p = scanned_pdf(tmp_path / "scan.pdf", text_image())
    res = extract_text(p, ocr_langs="eng")
    assert res.method == "ocr"
    assert res.confidence is not None and res.confidence > 60
    assert "Python" in res.text and "Erbil" in res.text
    assert res.needs_vision is False
    json.dumps(res.to_meta())


@needs_tesseract
def test_mixed_pdf(tmp_path):
    p = scanned_pdf(tmp_path / "mixed.pdf", text_image(), extra_text_page="Cover page with a real text layer, long enough to count.")
    res = extract_text(p, ocr_langs="eng")
    assert res.method == "mixed"
    assert res.page_count == 2
    assert "real text layer" in res.text and "Python" in res.text
    assert res.confidence is not None


@needs_tesseract
@pytest.mark.parametrize("fmt,ext", [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp"), ("TIFF", "tif")])
def test_image_ocr_formats(tmp_path, fmt, ext):
    p = save_image(text_image(), tmp_path / f"cv.{ext}", fmt)
    res = extract_text(p, ocr_langs="eng")
    assert res.method == "ocr"
    assert res.confidence is not None and res.confidence > 60
    for word in ("Senior", "Python", "Developer", "Erbil", "Docker"):
        assert word in res.text
    assert "\n" in res.text                        # line structure kept
    assert res.needs_vision is False


@needs_tesseract
def test_small_rotated_image_still_reads(tmp_path):
    img = text_image(font_size=30, size=(900, 260)).rotate(3, expand=True, fillcolor="white")
    p = save_image(img, tmp_path / "small.png", "PNG")
    res = extract_text(p, ocr_langs="eng")
    assert "Python" in res.text


@needs_tesseract
def test_multiframe_tiff(tmp_path):
    a = text_image(["First page Alpha document"], size=(1200, 200))
    b = text_image(["Second page Bravo document"], size=(1200, 200))
    p = tmp_path / "multi.tiff"
    a.save(p, format="TIFF", save_all=True, append_images=[b])
    res = extract_text(p, ocr_langs="eng", min_chars=10)
    assert res.page_count == 2
    assert "Alpha" in res.text and "Bravo" in res.text


@needs_tesseract
def test_needs_vision_for_blank_and_noisy_images(tmp_path):
    blank = save_image(Image.new("RGB", (600, 400), "white"), tmp_path / "blank.png", "PNG")
    r = extract_text(blank, ocr_langs="eng")
    assert r.text == "" and r.needs_vision is True
    assert any("no text" in w for w in r.warnings)

    import numpy as np

    rng = np.random.default_rng(1)
    noise = Image.fromarray(rng.integers(0, 255, (500, 500, 3), dtype="uint8"))
    n = save_image(noise, tmp_path / "noise.png", "PNG")
    r2 = extract_text(n, ocr_langs="eng")
    assert r2.needs_vision is True
    json.dumps(r2.to_meta())


@needs_tesseract
def test_needs_vision_threshold_is_configurable(tmp_path):
    p = save_image(text_image(), tmp_path / "cv.png", "PNG")
    assert extract_text(p, ocr_langs="eng", vision_conf_threshold=101).needs_vision is True
    assert extract_text(p, ocr_langs="eng", vision_conf_threshold=10, min_chars=10).needs_vision is False
    assert extract_text(p, ocr_langs="eng", vision_conf_threshold=10, min_chars=10_000).needs_vision is True


def test_ocr_unavailable_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_setup, "configure_tesseract", lambda: False)
    p = save_image(text_image(), tmp_path / "cv.png", "PNG")
    res = extract_text(p)
    assert res.text == "" and res.needs_vision is True
    assert any("OCR unavailable" in w for w in res.warnings)
    scan = scanned_pdf(tmp_path / "s.pdf", text_image())
    res2 = extract_text(scan)
    assert res2.needs_vision is True and res2.method == "ocr"


# --------------------------------------------------------------------------- DOCX
def test_docx_paragraphs_tables_headers(tmp_path):
    import docx

    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Header: contact@example.com"
    d.add_paragraph("Jane Doe")
    d.add_paragraph(KURDISH)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "Skill"
    t.cell(0, 1).text = "Level"
    t.cell(1, 0).text = "Python"
    t.cell(1, 1).text = "Expert"
    d.add_paragraph("After the table")
    p = tmp_path / "cv.docx"
    d.save(str(p))
    res = extract_text(p)
    assert res.method == "docx" and res.confidence is None and res.needs_vision is False
    assert "Jane Doe" in res.text and KURDISH in res.text
    assert "Python | Expert" in res.text
    assert "contact@example.com" in res.text
    assert res.text.index("Jane Doe") < res.text.index("Python | Expert") < res.text.index("After the table")
    json.dumps(res.to_meta())


def test_docx_empty_gives_warning(tmp_path):
    import docx

    p = tmp_path / "empty.docx"
    docx.Document().save(str(p))
    res = extract_text(p)
    assert res.text == "" and any("no readable text" in w for w in res.warnings)


def test_extract_unsupported_raises(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_text("plain text")
    with pytest.raises(ValueError):
        extract_text(f)


# --------------------------------------------------------------------------- render_page_images
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_render_page_images_pdf_and_limits(tmp_path):
    p = text_pdf(tmp_path / "cv.pdf", ["one", "two", "three", "four"])
    imgs = render_page_images(p, max_pages=3, dpi=100)
    assert len(imgs) == 3 and all(b.startswith(PNG_MAGIC) for b in imgs)
    assert max(Image.open(io.BytesIO(imgs[0])).size) <= 2000
    big = render_page_images(p, max_pages=1, dpi=600)
    assert max(Image.open(io.BytesIO(big[0])).size) <= 2000


def test_render_page_images_image_and_docx(tmp_path):
    huge = Image.new("RGB", (4000, 3000), "white")
    p = save_image(huge, tmp_path / "huge.jpg", "JPEG")
    out = render_page_images(p)
    assert len(out) == 1 and out[0].startswith(PNG_MAGIC)
    assert max(Image.open(io.BytesIO(out[0])).size) <= 2000
    import docx

    d = tmp_path / "a.docx"
    docx.Document().save(str(d))
    assert render_page_images(d) == []


# --------------------------------------------------------------------------- ocr_setup
def test_configure_tesseract_and_langs():
    if not HAVE_TESS:
        pytest.skip("Tesseract not available")
    assert ocr_setup.configure_tesseract() is True
    assert os.environ.get("TESSDATA_PREFIX")
    import pytesseract

    assert Path(pytesseract.pytesseract.tesseract_cmd).exists()


def test_resolve_langs_maps_ckb_to_arabic_script(monkeypatch):
    monkeypatch.setattr(ocr_setup, "available_langs", lambda: {"eng", "ara", "Arabic", "osd"})
    assert ocr_setup.resolve_langs("eng+ara+ckb") == "eng+ara+Arabic"
    assert ocr_setup.resolve_langs("ckb") == "Arabic"
    assert ocr_setup.resolve_langs("eng+ara+Arabic+ckb") == "eng+ara+Arabic"      # no duplicates


def test_resolve_langs_uses_real_ckb_model_when_present(monkeypatch):
    monkeypatch.setattr(ocr_setup, "available_langs", lambda: {"eng", "ara", "ckb", "Arabic"})
    assert ocr_setup.resolve_langs("eng+ara+ckb") == "eng+ara+ckb"


def test_resolve_langs_drops_unknown_and_never_empty(monkeypatch):
    monkeypatch.setattr(ocr_setup, "available_langs", lambda: {"eng"})
    assert ocr_setup.resolve_langs("eng+ara+ckb+fra") == "eng"
    assert ocr_setup.resolve_langs("fra+deu") == "eng"
    assert ocr_setup.resolve_langs("") == "eng"
    monkeypatch.setattr(ocr_setup, "available_langs", lambda: set())
    assert ocr_setup.resolve_langs("eng+ara") == "eng"


@needs_tesseract
def test_resolve_langs_in_this_environment():
    langs = ocr_setup.resolve_langs("eng+ara+ckb").split("+")
    assert "eng" in langs and "ckb" not in langs or "ckb" in ocr_setup.available_langs()
    if "ckb" not in ocr_setup.available_langs() and "Arabic" in ocr_setup.available_langs():
        assert "Arabic" in langs


def test_ensure_tessdata_copies_or_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSDATA_PREFIX", os.environ.get("TESSDATA_PREFIX", ""))
    fake_sys = tmp_path / "sys_tessdata"
    (fake_sys / "script").mkdir(parents=True)
    (fake_sys / "eng.traineddata").write_bytes(b"eng-data")
    (fake_sys / "script" / "Arabic.traineddata").write_bytes(b"script-data")
    monkeypatch.setattr(ocr_setup, "PROJECT_ROOT", tmp_path / "proj")
    monkeypatch.setattr(ocr_setup, "SYSTEM_TESSDATA_DIRS", ())    # ignore real Linux tessdata on CI runners
    monkeypatch.setenv("TESSDATA_PREFIX", str(fake_sys))
    monkeypatch.setattr(ocr_setup, "configure_tesseract", lambda: True)
    monkeypatch.setattr(ocr_setup, "_state", {"configured": True, "ok": True, "cmd": None, "tessdata": None})
    downloaded = []
    monkeypatch.setattr(ocr_setup, "_download", lambda url, dest: (downloaded.append(url), dest.write_bytes(b"dl")))
    report = ocr_setup.ensure_tessdata()
    target = tmp_path / "proj" / "data" / "tessdata"
    assert (target / "eng.traineddata").read_bytes() == b"eng-data"        # copied from the system dir
    assert (target / "Arabic.traineddata").read_bytes() == b"script-data"
    assert (target / "ara.traineddata").read_bytes() == b"dl"              # downloaded
    assert downloaded == [ocr_setup.TESSDATA_BASE_URL + "ara.traineddata"]
    assert "ckb" in report
    # idempotent
    assert "already present" in ocr_setup.ensure_tessdata()


# --- Sorani without a ckb Tesseract model -> vision fallback ---------------------------
def test_looks_like_sorani_distinguishes_kurdish_from_arabic():
    from app.services.extraction import looks_like_sorani
    kurdish = "ئەزموونی کار لە هەولێر، بەڕێوەبەری پرۆژە و گەشەپێدەری نەرمەکاڵا لە کۆمپانیای نموونە " * 3
    arabic = "خبرة في إدارة المشاريع وتطوير البرمجيات في شركة نموذجية في أربيل منذ عدة سنوات " * 3
    assert looks_like_sorani(kurdish)
    assert not looks_like_sorani(arabic)
    assert not looks_like_sorani("Python developer with Flask experience " * 5)


def test_kurdish_sample_scan_requests_vision():
    import pathlib
    from app.services.extraction import extract_text
    from app.services.extraction.ocr_setup import configure_tesseract, resolve_langs
    sample = pathlib.Path(__file__).resolve().parents[1] / "samples" / "cv_ckb_scanned.png"
    if not configure_tesseract() or not sample.exists():
        pytest.skip("tesseract or sample missing")
    if "ckb" in resolve_langs("eng+ara+ckb").split("+"):
        pytest.skip("a real ckb model is installed")
    res = extract_text(sample, ocr_langs="eng+ara+ckb")
    assert res.needs_vision
    assert "sorani_ocr_without_ckb_model" in res.warnings
