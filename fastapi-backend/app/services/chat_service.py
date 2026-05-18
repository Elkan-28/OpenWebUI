"""
Open WebUI–compatible chat orchestration: file context injection, Qwen proxy, message persistence.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.models import FileRecord, Message, SessionLocal, Thread
from app.services.dashscope_messages import extract_llm_kwargs
from app.services.qwen_service import QwenService


def normalize_messages_for_llm(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Reduce Open WebUI / multimodal payloads to OpenAI-style role + text content."""
    out: List[Dict[str, Any]] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role") or "user"
        content = m.get("content")
        if content is None:
            content = ""
        if isinstance(content, list):
            parts: List[str] = []
            for p in content:
                if isinstance(p, dict):
                    if p.get("type") == "text":
                        parts.append(str(p.get("text", "")))
                    elif "text" in p:
                        parts.append(str(p["text"]))
                elif isinstance(p, str):
                    parts.append(p)
            content = "\n".join(parts)
        out.append({"role": role, "content": str(content)})
    return out


def collect_file_ids(files: Any) -> List[str]:
    ids: List[str] = []
    if not files or not isinstance(files, list):
        return ids
    for f in files:
        if isinstance(f, dict):
            fid = f.get("id")
            if fid is None and f.get("file") and isinstance(f["file"], dict):
                fid = f["file"].get("id")
            if fid is not None:
                ids.append(str(fid))
        elif isinstance(f, str):
            ids.append(f)
    return ids


def build_file_context_block(db: Session, file_ids: List[str], max_total: int = 120_000) -> str:
    chunks: List[str] = []
    total = 0
    for fid in file_ids:
        rec = db.query(FileRecord).filter(FileRecord.id == fid).first()
        if not rec or not (rec.parsed_content or "").strip():
            continue
        body = rec.parsed_content or ""
        block = f'\n<file id="{fid}" name="{rec.filename}">\n{body}\n</file>\n'
        if total + len(block) > max_total:
            remain = max(0, max_total - total)
            chunks.append(block[:remain] + "\n...[truncated]\n")
            break
        chunks.append(block)
        total += len(block)
    return "".join(chunks)


def inject_file_context(messages: List[Dict[str, Any]], file_context: str) -> List[Dict[str, Any]]:
    if not file_context.strip():
        return messages
    msgs = copy.deepcopy(messages)
    ctx = {
        "role": "system",
        "content": "The user attached files. Use the following extracted text as context when answering.\n"
        + file_context,
    }
    idx = 0
    while idx < len(msgs) and msgs[idx].get("role") == "system":
        idx += 1
    msgs.insert(idx, ctx)
    return msgs


def get_or_create_thread(db: Session, chat_id: str) -> Thread:
    t = db.query(Thread).filter(Thread.openwebui_chat_id == chat_id).first()
    if t:
        return t
    t = Thread(openwebui_chat_id=chat_id, title=f"Chat {chat_id[:8]}…")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _persist_exchange(db: Session, thread: Thread, user_text: str, assistant_text: str) -> None:
    db.add(Message(thread_id=thread.id, role="user", content=user_text))
    db.add(Message(thread_id=thread.id, role="assistant", content=assistant_text))
    thread.updated_at = datetime.utcnow()
    db.commit()


def _stringify_assistant_content(c: Any) -> str:
    """Normalize OpenAI/DashScope `message.content` (str, list of parts, dict, null) to plain text."""
    if c is None:
        return ""
    if isinstance(c, str):
        return c
    if isinstance(c, (int, float, bool)):
        return str(c)
    if isinstance(c, list):
        parts: List[str] = []
        for p in c:
            s = _stringify_assistant_content(p)
            if s:
                parts.append(s)
        return "\n".join(parts)
    if isinstance(c, dict):
        for key in ("text", "content"):
            if key in c:
                s = _stringify_assistant_content(c.get(key))
                if s:
                    return s
        for key in ("message", "value", "output_text", "output"):
            v = c.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""
    return ""


def extract_assistant_text_from_openai_response(data: Dict[str, Any]) -> str:
    """Return assistant plain text. Never stringify JSON `null` as the literal word \"null\"."""
    try:
        msg = data["choices"][0]["message"]
        c = msg.get("content")
        return _stringify_assistant_content(c)
    except (KeyError, IndexError, TypeError):
        return ""


def extract_delta_from_sse_line(line: str) -> Optional[str]:
    s = line.strip()
    if not s.startswith("data:"):
        return None
    payload = s[5:].strip()
    if payload == "[DONE]":
        return None
    try:
        j = json.loads(payload)
        choices = j.get("choices") or []
        if not choices:
            return None
        delta = choices[0].get("delta") or {}
        return delta.get("content")
    except json.JSONDecodeError:
        return None


def _last_user_plaintext(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return str(m.get("content") or "")
    return ""


def _extract_openwebui_user_text(um: Dict[str, Any]) -> str:
    """Pull plain / multimodal text from Open WebUI `user_message` when `messages` is omitted."""
    content = um.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                parts.append(str(p.get("text", "")))
        return "\n".join(parts)
    merged = um.get("merged")
    if isinstance(merged, dict):
        mc = merged.get("content")
        if isinstance(mc, str):
            return mc
    return ""


def _messages_include_user(messages: List[Dict[str, Any]]) -> bool:
    return any(isinstance(m, dict) and m.get("role") == "user" for m in messages)


def _merge_openwebui_messages(body: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Persisted (non-temporary) chats often send `user_message` only; the stock server loads history.
    We synthesize at least one user turn from `user_message` when missing.
    """
    raw: List[Dict[str, Any]] = [m for m in (body.get("messages") or []) if isinstance(m, dict)]
    if _messages_include_user(raw):
        return raw
    um = body.get("user_message")
    if not isinstance(um, dict):
        return raw
    text = _extract_openwebui_user_text(um).strip()
    if not text:
        return raw
    return [*raw, {"role": "user", "content": text}]


class ChatOrchestrator:
    def __init__(self, db: Session, settings: Optional[Settings] = None):
        self.db = db
        self.settings = settings or get_settings()
        self.svc = QwenService(self.settings)

    async def complete(self, body: Dict[str, Any]):
        raw_messages: List[Dict[str, Any]] = _merge_openwebui_messages(body)
        if not raw_messages:
            raise HTTPException(status_code=400, detail="messages required")

        chat_id = body.get("chat_id")
        files = body.get("files")
        model = body.get("model")
        if self.settings.LLM_LOCK_MODEL:
            model = self.settings.QWEN_MODEL
        elif not model:
            model = self.settings.QWEN_MODEL
        # UI uses `generateOpenAIChatCompletion` → `response.json()` only. Stock WebUI streams via Socket.IO;
        # SSE here breaks parsing. Always return a single JSON completion object.
        stream = False

        file_ids = collect_file_ids(files)
        ctx = build_file_context_block(self.db, file_ids)
        messages = normalize_messages_for_llm(raw_messages)
        messages = inject_file_context(messages, ctx)

        user_snapshot = _last_user_plaintext(messages)
        chat_key = str(chat_id) if chat_id else None
        llm_kwargs = extract_llm_kwargs(body)

        if stream:
            return await self._stream_response(messages, model, chat_key, user_snapshot, llm_kwargs)
        data = await self.svc.chat_completions(messages, model=model, **llm_kwargs)
        assistant = extract_assistant_text_from_openai_response(data)
        if chat_key and assistant:
            thread = get_or_create_thread(self.db, chat_key)
            _persist_exchange(
                self.db,
                thread,
                user_snapshot[:50_000],
                assistant[:500_000],
            )
        return data

    async def _stream_response(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str],
        chat_key: Optional[str],
        user_snapshot: str,
        llm_kwargs: Optional[Dict[str, Any]] = None,
    ):
        llm_kwargs = llm_kwargs or {}

        async def gen() -> AsyncIterator[str]:
            pieces: List[str] = []
            try:
                async for line in self.svc.chat_completions_stream(messages, model=model, **llm_kwargs):
                    yield line
                    if not isinstance(line, str):
                        continue
                    for seg in line.splitlines():
                        d = extract_delta_from_sse_line(seg)
                        if d:
                            pieces.append(d)
            finally:
                if chat_key and pieces:
                    s = SessionLocal()
                    try:
                        thread = get_or_create_thread(s, chat_key)
                        _persist_exchange(
                            s,
                            thread,
                            user_snapshot[:50_000],
                            "".join(pieces)[:500_000],
                        )
                    finally:
                        s.close()

        return StreamingResponse(gen(), media_type="text/event-stream")
