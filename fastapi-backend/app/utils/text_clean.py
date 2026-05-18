"""Normalize extracted document text for RAG / indexing."""

from __future__ import annotations

import re
import unicodedata


def clean_text(text: str, *, collapse_blank: bool = True) -> str:
    if not text:
        return ""
    # Unicode normalize (compatibility decomposition then compose)
    t = unicodedata.normalize("NFKC", text)
    # Remove most control chars except newline/tab
    t = "".join(ch for ch in t if ch == "\n" or ch == "\t" or unicodedata.category(ch) != "Cc" or ch in "\r")
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    # Soft hyphen, zero-width space
    t = t.replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    if collapse_blank:
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()
