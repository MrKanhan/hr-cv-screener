"""PDF extraction: PyMuPDF text layer first, OCR for pages that have (almost) no text."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import ocr_setup
from .image_ocr import OCRUnavailable, normalise_image_png, ocr_image
from .text_utils import clean_text

try:  # PyMuPDF >= 1.24 exposes `pymupdf`; older builds only `fitz`
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore

log = logging.getLogger(__name__)

MIN_PAGE_CHARS = 25     # fewer text-layer characters than this -> treat the page as scanned
OCR_DPI = 300
MAX_PAGES = 60          # hard cap on processed pages
MAX_OCR_PAGES = 20      # hard cap on OCR'd pages (speed)


@dataclass
class PDFResult:
    pages: list[str] = field(default_factory=list)
    page_count: int = 0
    ocr_pages: int = 0
    text_pages: int = 0
    ocr_word_confs: list[tuple[float, int]] = field(default_factory=list)   # (mean conf, word count) per OCR page
    ocr_attempted: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def confidence(self) -> float | None:
        total = sum(w for _, w in self.ocr_word_confs)
        if not total:
            return None
        return sum(c * w for c, w in self.ocr_word_confs) / total


def open_pdf(path: str | Path):
    """Open a PDF, raising a clear ValueError when it is corrupt or password protected."""
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise ValueError(f"PDF could not be opened (corrupt file?): {exc}") from exc
    if doc.needs_pass:
        if not doc.authenticate(""):
            doc.close()
            raise ValueError("PDF is password protected")
    return doc


def render_page_pil(page, dpi: int) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    mode = "L" if pix.n == 1 else "RGB"
    if pix.n not in (1, 3):
        pix = fitz.Pixmap(fitz.csRGB, pix)
        mode = "RGB"
    return Image.frombytes(mode, (pix.width, pix.height), pix.samples)


def extract_pdf(path: str | Path, ocr_langs: str = "eng+ara+ckb") -> PDFResult:
    res = PDFResult()
    doc = open_pdf(path)
    try:
        res.page_count = doc.page_count
        total = min(doc.page_count, MAX_PAGES)
        if doc.page_count > MAX_PAGES:
            res.warnings.append(f"PDF has {doc.page_count} pages; only the first {MAX_PAGES} were read")
        tesseract_missing_warned = False
        for i in range(total):
            try:
                page = doc.load_page(i)
                layer = clean_text(page.get_text("text"))
            except Exception as exc:
                res.warnings.append(f"page {i + 1}: could not read text layer ({exc})")
                res.pages.append("")
                continue
            if len(layer) >= MIN_PAGE_CHARS:
                res.pages.append(layer)
                res.text_pages += 1
                continue
            # Scanned / image-only page -> OCR
            res.ocr_attempted = True
            if res.ocr_pages >= MAX_OCR_PAGES:
                res.pages.append(layer)
                if not any("OCR limit" in w for w in res.warnings):
                    res.warnings.append(f"OCR limit reached ({MAX_OCR_PAGES} pages); remaining scanned pages skipped")
                continue
            try:
                img = render_page_pil(page, OCR_DPI)
                ocr = ocr_image(img, ocr_langs)
            except OCRUnavailable as exc:
                if not tesseract_missing_warned:
                    res.warnings.append(f"OCR unavailable: {exc}")
                    tesseract_missing_warned = True
                res.pages.append(layer)
                continue
            except Exception as exc:
                res.warnings.append(f"page {i + 1}: OCR failed ({exc})")
                res.pages.append(layer)
                continue
            res.ocr_pages += 1
            text = ocr.text if len(ocr.text) >= len(layer) else layer
            res.pages.append(text)
            if ocr.confidence is not None and ocr.words:
                res.ocr_word_confs.append((ocr.confidence, ocr.words))
    finally:
        doc.close()
    return res


def render_pdf_pages(path: str | Path, max_pages: int = 3, dpi: int = 150, max_side: int = 2000) -> list[bytes]:
    out: list[bytes] = []
    doc = open_pdf(path)
    try:
        for i in range(min(doc.page_count, max_pages)):
            img = render_page_pil(doc.load_page(i), dpi)
            out.append(normalise_image_png(img, max_side))
    finally:
        doc.close()
    return out
