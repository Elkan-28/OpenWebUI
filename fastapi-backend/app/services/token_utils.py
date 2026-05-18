"""
Token estimation (tiktoken heuristic) and usage extraction from OpenAI-shaped responses.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import get_logger

log = get_logger(__name__)

try:
    import tiktoken

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:  # pragma: no cover
    _ENC = None


def estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    if _ENC is None:
        return max(1, len(text) // 2)
    try:
        return len(_ENC.encode(text))
    except Exception:
        return max(1, len(text) // 2)


def estimate_messages_tokens(messages: List[Dict[str, Any]]) -> int:
    total = 0
    for m in messages:
        try:
            total += estimate_text_tokens(json.dumps(m, ensure_ascii=False))
        except Exception:
            total += 100
    return total + 4 * len(messages)


def extract_usage_from_response(data: Dict[str, Any]) -> Tuple[int, int, int]:
    usage = data.get("usage") or {}
    pt = int(usage.get("prompt_tokens") or 0)
    ct = int(usage.get("completion_tokens") or 0)
    tt = int(usage.get("total_tokens") or (pt + ct))
    return pt, ct, tt
