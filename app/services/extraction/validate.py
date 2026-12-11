"""Upload validation: file type detection by magic bytes, size/emptiness checks and corruption guards.

Reason keys raised through ``ValueError``: ``too_large``, ``empty``, ``unsupported_type``, ``corrupt``
Password-protected PDFs are reported as ``corrupt`` too, with ``exc.detail == "encrypted"`` for a clearer message.
"""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from typing import Union

MIME_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "tiff": "image/tiff",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
IMAGE_TYPES = ("jpg", "png", "webp", "tiff")

# Guard against decompression bombs (Pillow warns at this value, errors at 2x).
MAX_IMAGE_PIXELS = 100_000_000
# Max uncompressed size we accept for word/document.xml inside a DOCX.
MAX_DOCX_XML_BYTES = 100 * 1024 * 1024

class UploadRejected(ValueError):
    """ValueError whose text is the reason key; ``detail`` optionally refines it (e.g. 'encrypted')."""

    def __init__(self, reason: str, detail: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


PathOrBytes = Union[str, os.PathLike, bytes, bytearray]


def _read_head(src: PathOrBytes, n: int = 16) -> bytes:
    if isinstance(src, (bytes, bytearray)):
        return bytes(src[:n])
    with open(src, "rb") as fh:
        return fh.read(n)


def _is_docx(src: PathOrBytes) -> bool:
    try:
        fh = io.BytesIO(bytes(src)) if isinstance(src, (bytes, bytearray)) else open(src, "rb")
        with fh:
            with zipfile.ZipFile(fh) as zf:
                try:
                    info = zf.getinfo("word/document.xml")
                except KeyError:
                    return False
                return info.file_size <= MAX_DOCX_XML_BYTES
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return False


def detect_file_type(path_or_bytes: PathOrBytes) -> str | None:
    """Return 'pdf', 'jpg', 'png', 'webp', 'tiff', 'docx' or None, judged by magic bytes only."""
    try:
        head = _read_head(path_or_bytes, 16)
    except OSError:
        return None
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\x89PNG"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        return "docx" if _is_docx(path_or_bytes) else None
    return None


def _check_image(path: str | os.PathLike) -> None:
    import warnings

    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with warnings.catch_warnings(), Image.open(path) as im:
            warnings.simplefilter("ignore")
            w, h = im.size
            if w * h > MAX_IMAGE_PIXELS:
                raise ValueError("corrupt")
            im.verify()
    except ValueError:
        raise
    except Exception as exc:  # DecompressionBombError/Warning, UnidentifiedImageError, truncated data...
        raise ValueError("corrupt") from exc


def _check_pdf(path: str | os.PathLike) -> None:
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover
        import fitz  # type: ignore
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise ValueError("corrupt") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise UploadRejected("corrupt", "encrypted")
        if doc.page_count < 1:
            raise ValueError("corrupt")
        doc.load_page(0)
    except ValueError:
        raise
    except Exception as exc:
        raise UploadRejected("corrupt") from exc
    finally:
        doc.close()


def _check_docx(path: str | os.PathLike) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            if zf.testzip() is not None:
                raise ValueError("corrupt")
        import docx  # python-docx

        docx.Document(str(path))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("corrupt") from exc


def validate_upload(path: str | os.PathLike, max_bytes: int) -> tuple[str, str]:
    """Validate a saved upload. Returns (file_type, mime) or raises ValueError(reason_key)."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as exc:
        raise ValueError("corrupt") from exc
    if size <= 0:
        raise ValueError("empty")
    if size > max_bytes:
        raise ValueError("too_large")
    ftype = detect_file_type(p)
    if ftype is None:
        raise ValueError("unsupported_type")
    if ftype == "pdf":
        _check_pdf(p)
    elif ftype in IMAGE_TYPES:
        _check_image(p)
    elif ftype == "docx":
        _check_docx(p)
    return ftype, MIME_TYPES[ftype]
