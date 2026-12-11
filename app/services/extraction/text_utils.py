"""Text clean-up shared by all extractors. Keeps Arabic/Kurdish Unicode intact (no ASCII folding)."""
from __future__ import annotations

import re
import unicodedata

# Control chars (except \n and \t), BOM, zero-width space, soft hyphen, bidi marks/embeddings/isolates.
# ZWNJ (U+200C) and ZWJ (U+200D) are kept: they are significant in Persian/Kurdish/Arabic orthography.
_STRIP_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f﻿​­‎‏‪-‮⁦-⁩  ]"
)
_PRESENTATION_RE = re.compile("[ﭐ-﷿ﹰ-﻿]+")
_SPACES_RE = re.compile(r"[ \t  -   　]+")
_BLANKS_RE = re.compile(r"\n{3,}")


def _fold_presentation(m: re.Match) -> str:
    # Arabic presentation forms (common in PDF text layers) -> base letters, so keyword matching works.
    return unicodedata.normalize("NFKC", m.group(0))


def clean_text(text: str | None) -> str:
    """Strip control characters, normalise whitespace but keep line breaks (one blank line max)."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n").replace(" ", "\n")
    text = _PRESENTATION_RE.sub(_fold_presentation, text)
    text = _STRIP_RE.sub("", text)
    text = _SPACES_RE.sub(" ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = _BLANKS_RE.sub("\n\n", text)
    return text.strip()


def join_pages(pages: list[str]) -> str:
    """Join per-page texts with a blank line, skipping empty pages."""
    return "\n\n".join(p for p in (clean_text(x) for x in pages) if p)
