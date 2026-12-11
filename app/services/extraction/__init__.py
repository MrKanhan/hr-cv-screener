"""Text extraction for uploaded CVs (PDF text layer, scanned PDF/image OCR, DOCX).

Public API: ``extract_text``, ``render_page_images``, ``ExtractionResult``; upload checks live in ``validate``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .text_utils import clean_text, join_pages
from .validate import detect_file_type, validate_upload

log = logging.getLogger(__name__)

__all__ = [
    "ExtractionResult", "extract_text", "render_page_images", "detect_file_type", "validate_upload",
]


@dataclass
class ExtractionResult:
    text: str
    page_count: int
    confidence: float | None          # mean OCR word confidence 0-100; None = pure text layer / docx
    method: str                       # 'text_layer' | 'ocr' | 'mixed' | 'docx'
    needs_vision: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_meta(self) -> dict:
        """JSON-safe dict stored in Candidate.ocr_meta."""
        return {
            "page_count": int(self.page_count),
            "confidence": None if self.confidence is None else round(float(self.confidence), 1),
            "method": str(self.method),
            "needs_vision": bool(self.needs_vision),
            "warnings": [str(w) for w in self.warnings],
            "chars": len(self.text),
        }


def _needs_vision(ocr_used: bool, conf: float | None, text: str, threshold: float, min_chars: int) -> bool:
    if not ocr_used:
        return False
    if len(text.strip()) < min_chars:
        return True
    return conf is None or conf < threshold


# Arabic-script letters that Arabic never uses but Sorani (and Persian) do.
_SORANI_HINT_LETTERS = frozenset("کیپچژگڤڕڵۆێەھ")


def looks_like_sorani(text: str) -> bool:
    """True when Arabic-script text contains a meaningful share of Kurdish/Persian-only letters."""
    letters = [c for c in text if "؀" <= c <= "ۿ" and c.isalpha()]
    if len(letters) < 40:
        return False
    hints = sum(1 for c in letters if c in _SORANI_HINT_LETTERS)
    return hints >= 5 and hints / len(letters) >= 0.03


def _sorani_without_model(ocr_used: bool, text: str, ocr_langs: str) -> bool:
    """Tesseract has no official Sorani model: when ckb was requested but only the generic Arabic-script model
    is installed, OCR confidence stays high while Kurdish letters are misread (ە→ه, ڕ→ر, ێ→ي). In that case the
    page image should go to a vision model even though the confidence looks fine."""
    if not ocr_used or "ckb" not in (ocr_langs or "").split("+"):
        return False
    try:
        from .ocr_setup import resolve_langs
        if "ckb" in resolve_langs(ocr_langs).split("+"):
            return False  # a real ckb model is installed
    except Exception:  # pragma: no cover - OCR setup problems are reported elsewhere
        pass
    return looks_like_sorani(text)


def _finish(res: "ExtractionResult", ocr_used: bool, ocr_langs: str) -> "ExtractionResult":
    if _sorani_without_model(ocr_used, res.text, ocr_langs):
        res.warnings.append("sorani_ocr_without_ckb_model")
        res.needs_vision = True
    return res


def extract_text(
    path,
    *,
    ocr_langs: str = "eng+ara+ckb",
    vision_conf_threshold: float = 60.0,
    min_chars: int = 80,
) -> ExtractionResult:
    """Extract text from a PDF, image or DOCX. Never raises for 'no text' (returns empty text + warning).

    Raises ValueError for unreadable/unsupported/encrypted files.
    """
    p = Path(path)
    ftype = detect_file_type(p)
    if ftype is None:
        raise ValueError("unsupported or unreadable file type")
    warnings: list[str] = []

    if ftype == "docx":
        from .docx import extract_docx

        text, w = extract_docx(p)
        warnings.extend(w)
        return ExtractionResult(text=text, page_count=1, confidence=None, method="docx",
                                needs_vision=False, warnings=warnings)

    if ftype == "pdf":
        from .pdf import extract_pdf

        res = extract_pdf(p, ocr_langs)
        warnings.extend(res.warnings)
        text = join_pages(res.pages)
        if res.ocr_pages and res.text_pages:
            method = "mixed"
        elif res.ocr_pages or (res.ocr_attempted and not res.text_pages):
            method = "ocr"
        else:
            method = "text_layer"
        conf = res.confidence
        ocr_used = res.ocr_attempted
        if not text:
            warnings.append("no text found in the document")
        return _finish(ExtractionResult(
            text=text, page_count=res.page_count, confidence=conf, method=method,
            needs_vision=_needs_vision(ocr_used, conf, text, vision_conf_threshold, min_chars),
            warnings=warnings,
        ), ocr_used, ocr_langs)

    # images
    from .image_ocr import OCRUnavailable, ocr_image_file

    try:
        pages, w = ocr_image_file(p, ocr_langs)
    except OCRUnavailable as exc:
        warnings.append(f"OCR unavailable: {exc}")
        return ExtractionResult(text="", page_count=1, confidence=None, method="ocr",
                                needs_vision=True, warnings=warnings + ["no text found in the document"])
    warnings.extend(w)
    text = join_pages([pg.text for pg in pages])
    total = sum(pg.words for pg in pages)
    conf = (sum((pg.confidence or 0.0) * pg.words for pg in pages) / total) if total else None
    if not text:
        warnings.append("no text found in the document")
    return _finish(ExtractionResult(
        text=text, page_count=len(pages), confidence=conf, method="ocr",
        needs_vision=_needs_vision(True, conf, text, vision_conf_threshold, min_chars), warnings=warnings,
    ), True, ocr_langs)


def render_page_images(path, *, max_pages: int = 3, dpi: int = 150) -> list[bytes]:
    """PNG bytes of the first pages (PDF) or the image itself (normalised, max ~2000px); DOCX -> []."""
    p = Path(path)
    ftype = detect_file_type(p)
    if ftype == "pdf":
        from .pdf import render_pdf_pages

        return render_pdf_pages(p, max_pages=max_pages, dpi=dpi)
    if ftype in ("jpg", "png", "webp", "tiff"):
        from PIL import ImageSequence, Image

        from .image_ocr import normalise_image_png

        out: list[bytes] = []
        with Image.open(p) as im:
            for i, frame in enumerate(ImageSequence.Iterator(im)):
                if i >= max_pages:
                    break
                out.append(normalise_image_png(frame.copy()))
        return out
    return []
