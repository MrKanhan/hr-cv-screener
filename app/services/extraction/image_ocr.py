"""Image OCR with Tesseract (pytesseract), preprocessed with Pillow + OpenCV."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from . import ocr_setup
from .text_utils import clean_text
from .validate import MAX_IMAGE_PIXELS

log = logging.getLogger(__name__)

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

MAX_FRAMES = 20          # multi-frame TIFF cap
OCR_MAX_SIDE = 5000      # downscale huge images before OCR (speed/memory)
MIN_SIDE_TARGET = 1600   # upscale smaller images so text height is OCR-friendly
GOOD_ENOUGH_CONF = 88.0  # skip the thresholded pass when the raw pass is already this good
TESSERACT_TIMEOUT = 180


class OCRUnavailable(RuntimeError):
    """Tesseract (or pytesseract) is not available."""


@dataclass
class OCRPage:
    text: str
    confidence: float | None   # mean word confidence 0-100, None if no words
    words: int


# --------------------------------------------------------------------------- preprocessing
def _flatten(img: Image.Image) -> Image.Image:
    """EXIF-orient and flatten transparency onto white; returns RGB or L."""
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    if img.mode in ("L", "RGB"):
        return img
    if img.mode in ("I;16", "I", "F"):
        import numpy as np

        arr = np.asarray(img, dtype="float64")
        top = arr.max() or 1.0
        return Image.fromarray((arr / top * 255).astype("uint8"), "L")
    return img.convert("RGB")


def _deskew(gray):
    """Rotate a grayscale numpy array to straighten text; ignores tiny and implausible angles."""
    import cv2
    import numpy as np

    h, w = gray.shape[:2]
    scale = 800.0 / max(h, w) if max(h, w) > 800 else 1.0
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale != 1.0 else gray
    _, bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = cv2.findNonZero(bw)
    if coords is None or len(coords) < 50:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    # normalise to (-45, 45]
    if angle > 45:
        angle -= 90
    elif angle < -45:
        angle += 90
    if abs(angle) < 0.4 or abs(angle) > 15:
        return gray
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _prepare_gray(img: Image.Image):
    import cv2
    import numpy as np

    img = _flatten(img)
    w, h = img.size
    longest = max(w, h)
    if longest > OCR_MAX_SIDE:
        f = OCR_MAX_SIDE / longest
        img = img.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
    elif longest < MIN_SIDE_TARGET:
        f = min(3.0, MIN_SIDE_TARGET / longest)
        img = img.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
    gray = np.asarray(img.convert("L"))
    try:
        gray = _deskew(gray)
    except Exception as exc:  # preprocessing must never kill OCR
        log.debug("deskew failed: %s", exc)
    return gray


def _threshold(gray):
    import cv2

    den = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21) \
        if gray.size <= 4_000_000 else cv2.medianBlur(gray, 3)
    block = max(15, (min(gray.shape[:2]) // 40) | 1)
    return cv2.adaptiveThreshold(den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 15)


# --------------------------------------------------------------------------- tesseract
def _data_to_page(data: dict) -> OCRPage:
    """Rebuild text (keeping line breaks) and mean word confidence from image_to_data output."""
    lines: dict[tuple, list[str]] = {}
    order: list[tuple] = []
    confs: list[float] = []
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if key not in lines:
            lines[key] = []
            order.append(key)
        lines[key].append(word)
        confs.append(conf)
    text = "\n".join(" ".join(lines[k]) for k in order)
    mean = sum(confs) / len(confs) if confs else None
    return OCRPage(text=clean_text(text), confidence=mean, words=len(confs))


def _run_tesseract(img: Image.Image, langs: str) -> OCRPage:
    import pytesseract

    data = pytesseract.image_to_data(
        img, lang=langs, config="--psm 3", output_type=pytesseract.Output.DICT, timeout=TESSERACT_TIMEOUT
    )
    return _data_to_page(data)


def _score(page: OCRPage, best_chars: int) -> float:
    if page.confidence is None:
        return -1.0
    share = (len(page.text) / best_chars) if best_chars else 1.0
    return page.confidence * (min(1.0, share) ** 0.5)


def ocr_image(img: Image.Image, langs: str = "eng+ara+ckb") -> OCRPage:
    """OCR one PIL image. Tries raw grayscale first and the thresholded version when needed; keeps the better."""
    if not ocr_setup.configure_tesseract():
        raise OCRUnavailable("Tesseract is not installed or could not be found")
    resolved = ocr_setup.resolve_langs(langs)
    gray = _prepare_gray(img)
    first = _run_tesseract(Image.fromarray(gray), resolved)
    if first.confidence is not None and first.confidence >= GOOD_ENOUGH_CONF and len(first.text) >= 40:
        return first
    try:
        second = _run_tesseract(Image.fromarray(_threshold(gray)), resolved)
    except OCRUnavailable:
        raise
    except Exception as exc:
        log.debug("thresholded OCR pass failed: %s", exc)
        return first
    best_chars = max(len(first.text), len(second.text))
    return first if _score(first, best_chars) >= _score(second, best_chars) else second


# --------------------------------------------------------------------------- files
def open_image_frames(path: str | Path):
    """Yield every frame of an image file as an independent PIL image (multi-frame TIFF/WEBP aware)."""
    from PIL import ImageSequence

    with Image.open(path) as im:
        for i, frame in enumerate(ImageSequence.Iterator(im)):
            if i >= MAX_FRAMES:
                break
            yield frame.copy()


def ocr_image_file(path: str | Path, langs: str = "eng+ara+ckb") -> tuple[list[OCRPage], list[str]]:
    """OCR every frame of an image file. Returns (pages, warnings)."""
    warnings: list[str] = []
    pages: list[OCRPage] = []
    try:
        frames = list(open_image_frames(path))
    except Exception as exc:
        raise ValueError(f"cannot read image: {exc}") from exc
    if not frames:
        raise ValueError("cannot read image: no frames")
    for idx, frame in enumerate(frames, 1):
        try:
            pages.append(ocr_image(frame, langs))
        except OCRUnavailable:
            raise
        except Exception as exc:
            warnings.append(f"OCR failed on frame {idx}: {exc}")
            pages.append(OCRPage("", None, 0))
    return pages, warnings


def normalise_image_png(img: Image.Image, max_side: int = 2000) -> bytes:
    """EXIF-orient, flatten and downscale (max_side px) an image; return PNG bytes."""
    img = _flatten(img)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    w, h = img.size
    longest = max(w, h)
    if longest > max_side:
        f = max_side / longest
        img = img.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
