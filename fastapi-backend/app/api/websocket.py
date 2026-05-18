"""
Native WebSocket for real-time chat (JSON protocol). Not Socket.IO.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.database.models import SessionLocal
from app.services.chat_service import (
    ChatOrchestrator,
    extract_delta_from_sse_line,
    get_or_create_thread,
    _persist_exchange,
)
from app.services.dashscope_messages import extract_llm_kwargs
from app.utils.logger import get_logger

router = APIRouter()
log = get_logger(__name__)


async def _send_json(ws: WebSocket, payload: Dict[str, Any]) -> None:
    await ws.send_text(json.dumps(payload, ensure_ascii=False))


@router.websocket("/ws")
async def websocket_chat(websocket: WebSocket):
    """
    Client → server (text JSON):
      {"action":"chat","body":{ ... same as POST /api/chat/completions ... }}

    Server → client:
      {"type":"start","request_id":"..."}
      {"type":"chunk","text":"..."}  (stream mode, aggregated deltas)
      {"type":"complete","response":{...}}  (non-stream: full OpenAI JSON)
      {"type":"error","message":"..."}
    """
    await websocket.accept()
    db = SessionLocal()
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await _send_json(websocket, {"type": "error", "message": "invalid json"})
                continue

            action = msg.get("action")
            if action != "chat":
                await _send_json(websocket, {"type": "error", "message": "unknown action"})
                continue

            body: Dict[str, Any] = dict(msg.get("body") or {})
            rid = str(msg.get("request_id") or uuid.uuid4())
            orch = ChatOrchestrator(db)
            stream = bool(body.get("stream", True))

            try:
                if stream:
                    await _send_json(websocket, {"type": "start", "request_id": rid})
                    # Rebuild messages like REST handler
                    from app.services.chat_service import (
                        normalize_messages_for_llm,
                        inject_file_context,
                        build_file_context_block,
                        collect_file_ids,
                        _last_user_plaintext,
                    )

                    raw_messages = list(body.get("messages") or [])
                    if not raw_messages:
                        await _send_json(websocket, {"type": "error", "message": "messages required"})
                        continue
                    chat_id = body.get("chat_id")
                    file_ids = collect_file_ids(body.get("files"))
                    ctx = build_file_context_block(db, file_ids)
                    messages = inject_file_context(normalize_messages_for_llm(raw_messages), ctx)
                    model = body.get("model")
                    user_snap = _last_user_plaintext(messages)
                    chat_key = str(chat_id) if chat_id else None
                    pieces: list[str] = []
                    llm_kw = extract_llm_kwargs(body)

                    async for line in orch.svc.chat_completions_stream(messages, model=model, **llm_kw):
                        if not isinstance(line, str):
                            continue
                        for seg in line.splitlines():
                            delta = extract_delta_from_sse_line(seg)
                            if delta:
                                pieces.append(delta)
                                await _send_json(websocket, {"type": "chunk", "text": delta, "request_id": rid})

                    if chat_key and pieces:
                        thread = get_or_create_thread(db, chat_key)
                        _persist_exchange(
                            db,
                            thread,
                            user_snap[:50_000],
                            "".join(pieces)[:500_000],
                        )
                    await _send_json(websocket, {"type": "end", "request_id": rid})
                else:
                    result = await orch.complete({**body, "stream": False})
                    await _send_json(
                        websocket,
                        {"type": "complete", "request_id": rid, "response": result},
                    )
            except Exception as e:
                log.exception("websocket chat error")
                await _send_json(websocket, {"type": "error", "message": str(e), "request_id": rid})
    except WebSocketDisconnect:
        log.info("WebSocket client disconnected")
    finally:
        db.close()
