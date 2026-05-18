"""Open Web UI–compatible task endpoints (title generation without Socket.IO)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import Thread, get_db
from app.services.chat_service import extract_assistant_text_from_openai_response, normalize_messages_for_llm
from app.services.qwen_service import QwenService
from app.utils.security import require_auth

router = APIRouter()

_TITLE_SYSTEM = (
    "You are a chat title generator. Given the conversation, output ONLY a single JSON object "
    'with one string field "title". The title must be under 50 characters, no line breaks, '
    "summarizing the user's topic. Use the same language as the user's main message."
)


def _heuristic_title_from_messages(messages: List[Dict[str, Any]], max_chars: int = 48) -> str:
    """When the title model output cannot be parsed, derive a short title from the latest user turn."""
    flat = normalize_messages_for_llm([m for m in messages if isinstance(m, dict)])
    for m in reversed(flat):
        if m.get("role") != "user":
            continue
        raw = str(m.get("content") or "").strip()
        if not raw:
            continue
        one_line = " ".join(raw.split())
        if len(one_line) <= max_chars:
            return one_line
        return one_line[: max_chars - 1] + "…"
    return "New Chat"


def _snippet_from_messages(messages: List[Dict[str, Any]], max_chars: int = 8000) -> str:
    flat = normalize_messages_for_llm([m for m in messages if isinstance(m, dict)])
    parts: List[str] = []
    for m in flat[-40:]:
        role = str(m.get("role") or "")
        content = str(m.get("content") or "")[:2000]
        parts.append(f"{role}: {content}")
    text = "\n".join(parts)
    return text[:max_chars]


def _parse_title_from_llm_text(text: str) -> Optional[str]:
    if not text or not text.strip():
        return None
    s = text.strip()
    if "```" in s:
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    try:
        i0 = s.find("{")
        i1 = s.rfind("}")
        if i0 != -1 and i1 > i0:
            j = json.loads(s[i0 : i1 + 1])
            if isinstance(j, dict):
                t = j.get("title")
                if isinstance(t, str) and t.strip():
                    return t.strip()[:512]
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    line = s.split("\n")[0].strip()
    if 2 <= len(line) <= 80 and "{" not in line:
        low = line.lower()
        if low in ("null", "none", "nil", "undefined", "n/a"):
            return None
        return line[:512]
    return None


def _persist_thread_title(db: Session, chat_id: str, new_title: str) -> None:
    title = new_title.strip()[:512]
    if not title:
        return
    t = db.query(Thread).filter(Thread.openwebui_chat_id == chat_id).first()
    if not t:
        return
    t.title = title
    t.updated_at = datetime.utcnow()
    if t.chat_json:
        try:
            inner = json.loads(t.chat_json)
            if isinstance(inner, dict):
                inner["title"] = title
                t.chat_json = json.dumps(inner, ensure_ascii=False)
        except json.JSONDecodeError:
            pass
    db.commit()


@router.post("/api/v1/tasks/title/completions")
async def task_title_completions(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    """
    Open Web UI `generateTitle()` calls this with `{ model, messages, chat_id? }`.
    Returns an OpenAI-style chat.completion JSON; message.content should contain `{"title":"..."}`.
    """
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise HTTPException(status_code=400, detail="messages required")

    raw_chat_id = body.get("chat_id")
    chat_id: Optional[str] = str(raw_chat_id).strip() if raw_chat_id else None

    snippet = _snippet_from_messages(messages)
    user_msgs: List[Dict[str, Any]] = [
        {"role": "system", "content": _TITLE_SYSTEM},
        {
            "role": "user",
            "content": "Conversation (latest messages last):\n\n" + snippet + "\n\nRespond with JSON only.",
        },
    ]

    mid = settings.QWEN_MODEL
    if not settings.LLM_LOCK_MODEL:
        m = body.get("model")
        if isinstance(m, str) and m.strip():
            mid = m.strip()

    svc = QwenService(settings)
    try:
        data = await svc.chat_completions(
            user_msgs,
            model=mid,
            max_tokens=150,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"title model error: {e}") from e

    raw = extract_assistant_text_from_openai_response(data)
    parsed = _parse_title_from_llm_text(raw or "")
    title = parsed if parsed else _heuristic_title_from_messages(messages)
    if title and chat_id:
        _persist_thread_title(db, chat_id, title)

    content = json.dumps({"title": title}, ensure_ascii=False)

    if isinstance(data, dict) and data.get("choices"):
        try:
            data["choices"][0]["message"]["content"] = content
        except (KeyError, IndexError, TypeError):
            pass
        return data

    return {
        "id": "title-gen",
        "object": "chat.completion",
        "model": mid,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {},
    }
