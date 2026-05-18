"""
Extract plain text from common office formats for RAG / chat context.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional, Tuple

from app.utils.logger import get_logger

log = get_logger(__name__)


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 80] + "\n\n...[truncated]..."


def parse_document(filename: str, data: bytes, max_chars: int = 400_000) -> Tuple[str, Optional[str]]:
    """
    Returns (extracted_text, error_message).
    """
    name = (filename or "file").lower()
    suffix = Path(name).suffix

    try:
        if suffix == ".pdf":
            return _parse_pdf(data, max_chars), None
        if suffix in (".docx", ".doc"):
            # .doc (legacy) is not reliably supported; try docx first
            if suffix == ".doc" and not data.startswith(b"PK"):
                return (
                    "",
                    "Legacy .doc is not supported; please upload .docx or convert to PDF.",
                )
            return _parse_docx(data, max_chars), None
        if suffix in (".xlsx", ".xlsm"):
            return _parse_xlsx(data, max_chars), None
        if suffix == ".xls":
            return _parse_xls_legacy(data, max_chars), None
        if suffix in (".pptx", ".ppt"):
            if suffix == ".ppt" and not data.startswith(b"PK"):
                return "", "Legacy .ppt is not supported; please upload .pptx."
            return _parse_pptx(data, max_chars), None
        if suffix in (".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm"):
            text = data.decode("utf-8", errors="replace")
            return _truncate(text, max_chars), None
        # Fallback: try utf-8 for unknown types
        text = data.decode("utf-8", errors="replace")
        if "\x00" in text[:2000]:
            return "", f"Binary format {suffix or 'unknown'} not supported for text extraction."
        return _truncate(text, max_chars), None
    except Exception as e:
        log.exception("parse_document failed for %s", filename)
        return "", str(e)


def _parse_pdf(data: bytes, max_chars: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for page in reader.pages:
        t = page.extract_text() or ""
        parts.append(t)
    return _truncate("\n\n".join(parts), max_chars)


def _parse_docx(data: bytes, max_chars: int) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    return _truncate("\n".join(paras), max_chars)


def _parse_xls_legacy(data: bytes, max_chars: int) -> str:
    try:
        import xlrd
    except ImportError:
        return ""
    book = xlrd.open_workbook(file_contents=data)
    lines: list[str] = []
    for sheet in book.sheets():
        lines.append(f"## Sheet: {sheet.name}")
        for r in range(sheet.nrows):
            row = [str(sheet.cell_value(r, c)) for c in range(sheet.ncols)]
            if any(x.strip() for x in row):
                lines.append("\t".join(row))
    return _truncate("\n".join(lines), max_chars)


def _parse_xlsx(data: bytes, max_chars: int) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in wb.worksheets:
        lines.append(f"## Sheet: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells = [str(c) if c is not None else "" for c in row]
            if any(x.strip() for x in cells):
                lines.append("\t".join(cells))
    wb.close()
    return _truncate("\n".join(lines), max_chars)


def _parse_pptx(data: bytes, max_chars: int) -> str:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for i, slide in enumerate(prs.slides, start=1):
        texts: list[str] = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text:
                texts.append(shape.text)
        if texts:
            parts.append(f"--- Slide {i} ---\n" + "\n".join(texts))
    return _truncate("\n\n".join(parts), max_chars)
