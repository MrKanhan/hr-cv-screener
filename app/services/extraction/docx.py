"""DOCX extraction: body paragraphs and tables in document order, plus headers/footers and text boxes."""
from __future__ import annotations

import logging
from pathlib import Path

from .text_utils import clean_text

log = logging.getLogger(__name__)

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _para_text(p) -> str:
    return p.text or ""


def _table_lines(table, out: list[str], depth: int = 0) -> None:
    for row in table.rows:
        seen: set[int] = set()
        cells: list[str] = []
        for cell in row.cells:
            if id(cell._tc) in seen:      # merged cells repeat the same underlying element
                continue
            seen.add(id(cell._tc))
            parts: list[str] = []
            for child in cell._tc.iterchildren():
                if child.tag == _W_NS + "p":
                    from docx.text.paragraph import Paragraph

                    t = _para_text(Paragraph(child, cell)).strip()
                    if t:
                        parts.append(t)
                elif child.tag == _W_NS + "tbl" and depth < 4:
                    from docx.table import Table

                    nested: list[str] = []
                    _table_lines(Table(child, cell), nested, depth + 1)
                    parts.extend(nested)
            if parts:
                cells.append(" ".join(parts))
        if cells:
            out.append(" | ".join(cells))


def _body_lines(doc) -> list[str]:
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    lines: list[str] = []
    for child in doc.element.body.iterchildren():
        if child.tag == _W_NS + "p":
            lines.append(_para_text(Paragraph(child, doc)))
        elif child.tag == _W_NS + "tbl":
            _table_lines(Table(child, doc), lines)
    return lines


def _header_footer_lines(doc) -> tuple[list[str], list[str]]:
    headers: list[str] = []
    footers: list[str] = []
    seen: set[str] = set()
    for section in doc.sections:
        for part, bucket in ((section.header, headers), (section.footer, footers)):
            try:
                if part is None or part.is_linked_to_previous:
                    continue
                for p in part.paragraphs:
                    t = p.text.strip()
                    if t and t not in seen:
                        seen.add(t)
                        bucket.append(t)
                for tbl in part.tables:
                    tmp: list[str] = []
                    _table_lines(tbl, tmp)
                    for t in tmp:
                        if t not in seen:
                            seen.add(t)
                            bucket.append(t)
            except Exception as exc:  # exotic header parts must not break extraction
                log.debug("header/footer skipped: %s", exc)
    return headers, footers


def _textbox_lines(doc, known: set[str]) -> list[str]:
    """Paragraphs inside text boxes (invisible to python-docx's API) that are not already in the body."""
    extra: list[str] = []
    try:
        for p in doc.element.body.iter(_W_NS + "p"):
            # only paragraphs living inside a txbxContent element
            anc = p.getparent()
            inside = False
            while anc is not None:
                if anc.tag == _W_NS + "txbxContent":
                    inside = True
                    break
                anc = anc.getparent()
            if not inside:
                continue
            t = "".join(x.text or "" for x in p.iter(_W_NS + "t")).strip()
            if t and t not in known:
                known.add(t)
                extra.append(t)
    except Exception as exc:
        log.debug("text box scan failed: %s", exc)
    return extra


def extract_docx(path: str | Path) -> tuple[str, list[str]]:
    """Return (text, warnings). Raises ValueError when the file is not a readable DOCX."""
    import docx

    try:
        doc = docx.Document(str(path))
    except Exception as exc:
        raise ValueError(f"DOCX could not be opened: {exc}") from exc
    warnings: list[str] = []
    body = _body_lines(doc)
    headers, footers = _header_footer_lines(doc)
    known = {ln.strip() for ln in body if ln.strip()}
    boxes = _textbox_lines(doc, known)
    parts = headers + body + boxes + footers
    text = clean_text("\n".join(parts))
    if not text:
        warnings.append("DOCX contains no readable text")
    return text, warnings
