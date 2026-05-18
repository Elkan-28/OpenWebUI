"""Lightweight text extraction helpers (extend for PDF, etc.)."""

from pathlib import Path


def read_text_file(path: Path, max_chars: int = 500_000) -> str:
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    return text[:max_chars]
