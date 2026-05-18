"""Optional OpenAI-compatible text embeddings (DashScope / OpenAI / any /v1/embeddings)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx

from app.config import Settings, get_settings
from app.utils.logger import get_logger

log = get_logger(__name__)


async def embed_texts(texts: List[str], settings: Optional[Settings] = None) -> Optional[List[List[float]]]:
    settings = settings or get_settings()
    if not settings.EMBEDDING_ENABLED:
        return None
    if not texts:
        return []
    base = settings.EMBEDDING_API_URL.rstrip("/")
    key = settings.EMBEDDING_API_KEY.strip()
    if not base or not key:
        log.warning("EMBEDDING_ENABLED but URL or API key missing")
        return None

    url = f"{base}/embeddings"
    payload: Dict[str, Any] = {
        "model": settings.EMBEDDING_MODEL,
        "input": texts if len(texts) > 1 else texts[0],
    }
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(url, json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        log.exception("embedding request failed: %s", e)
        return None

    items = data.get("data") or []
    if not items:
        return None
    # Sort by index if present
    try:
        items = sorted(items, key=lambda x: x.get("index", 0))
    except Exception:
        pass
    out: List[List[float]] = []
    for it in items:
        vec = it.get("embedding")
        if isinstance(vec, list):
            out.append([float(x) for x in vec])
    return out if len(out) == len(texts) else None


def serialize_embedding(vec: Optional[List[float]]) -> Optional[str]:
    if vec is None:
        return None
    return json.dumps(vec, separators=(",", ":"))
