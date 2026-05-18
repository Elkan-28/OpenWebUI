"""Recursive character splitting for RAG chunks."""

from __future__ import annotations

from typing import List, Tuple


def chunk_text(
    text: str,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
    separators: Tuple[str, ...] = ("\n\n", "\n", ". ", " ", ""),
) -> List[Tuple[str, int, int]]:
    """
    Returns list of (chunk_text, char_start, char_end) in original string coordinates.
    """
    if chunk_size <= 0:
        return []
    if chunk_overlap >= chunk_size:
        chunk_overlap = max(0, chunk_size // 5)
    if not text.strip():
        return []

    chunks: List[Tuple[str, int, int]] = []
    start = 0
    n = len(text)

    while start < n:
        end = min(start + chunk_size, n)
        piece = text[start:end]

        if end < n:
            best = -1
            for sep in separators:
                if not sep:
                    continue
                idx = piece.rfind(sep)
                if idx > chunk_size // 3:
                    best = max(best, idx + len(sep))
            if best > 0:
                end = start + best
                piece = text[start:end]

        piece = piece.strip()
        if piece:
            chunks.append((piece, start, end))
        if end >= n:
            break
        start = max(end - chunk_overlap, start + 1)

    return chunks
