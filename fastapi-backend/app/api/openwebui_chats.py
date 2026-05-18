"""
Persisted Open WebUI chats: list, load, create, update, delete.

Stores the full client `chat` payload as JSON on `Thread.chat_json` so history/models/files match the UI.
Threads created only by the LLM path (`Message` rows, no snapshot) are still listed and served via synthesis.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import Message, Thread, get_db
from app.utils.security import require_auth

router = APIRouter()

_PER_PAGE = 30


def _find_thread(db: Session, chat_id: str) -> Thread | None:
    """Resolve by Open WebUI chat id or legacy internal thread id."""
    t = db.query(Thread).filter(Thread.openwebui_chat_id == chat_id).first()
    if t:
        return t
    return db.query(Thread).filter(Thread.id == chat_id).first()


def _dt_unix(dt: Optional[datetime]) -> int:
    if dt is None:
        return 0
    return int(dt.timestamp())


def _synthesize_chat_payload(
    thread: Thread,
    db: Session,
    settings: Settings,
) -> Dict[str, Any]:
    """Build minimal `chat` for UI from ORM `Message` rows (compat LLM-only persistence)."""
    cid = thread.openwebui_chat_id or thread.id
    rows = (
        db.query(Message)
        .filter(Message.thread_id == thread.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    messages: List[Dict[str, str]] = [{"role": m.role, "content": m.content or ""} for m in rows]
    return {
        "id": cid,
        "title": thread.title or "New Chat",
        "models": [settings.QWEN_MODEL],
        "messages": messages,
        "params": {},
        "files": [],
        "tags": [],
    }


def _thread_archived(thread: Thread) -> bool:
    if not thread.chat_json:
        return False
    try:
        inner = json.loads(thread.chat_json)
    except json.JSONDecodeError:
        return False
    if not isinstance(inner, dict):
        return False
    meta = inner.get("meta")
    return isinstance(meta, dict) and bool(meta.get("archived"))


def _thread_to_sidebar_item(thread: Thread) -> Dict[str, Any]:
    cid = thread.openwebui_chat_id
    if not cid:
        cid = thread.id
    pinned = False
    if thread.chat_json:
        try:
            inner = json.loads(thread.chat_json)
            if isinstance(inner, dict):
                meta = inner.get("meta")
                if isinstance(meta, dict) and meta.get("pinned") is True:
                    pinned = True
        except json.JSONDecodeError:
            pass
    return {
        "id": cid,
        "title": thread.title or "New Chat",
        "created_at": _dt_unix(thread.created_at),
        "updated_at": _dt_unix(thread.updated_at),
        "last_read_at": None,
        "pinned": pinned,
        "folder_id": None,
        "meta": {},
        "type": None,
    }


def _normalize_tag_list(raw: Any) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            out.append({"name": item.strip()})
        elif isinstance(item, dict):
            n = item.get("name")
            if isinstance(n, str) and n.strip():
                out.append({"name": n.strip()})
    return out


def _load_inner_chat(
    t: Thread,
    db: Session,
    settings: Settings,
    chat_id: str,
) -> Dict[str, Any]:
    if t.chat_json:
        try:
            inner = json.loads(t.chat_json)
            if not isinstance(inner, dict):
                inner = _synthesize_chat_payload(t, db, settings)
        except json.JSONDecodeError:
            inner = _synthesize_chat_payload(t, db, settings)
    else:
        inner = _synthesize_chat_payload(t, db, settings)
    inner.setdefault("id", chat_id)
    return inner


def _persist_inner(db: Session, t: Thread, inner: Dict[str, Any], chat_id: str) -> None:
    inner["id"] = chat_id
    title = inner.get("title")
    if isinstance(title, str) and title.strip():
        t.title = title.strip()[:512]
    t.chat_json = json.dumps(inner)
    t.updated_at = datetime.utcnow()
    db.commit()


@router.get("/api/v1/chats/pinned")
async def chats_pinned_list(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.query(Thread).filter(Thread.chat_json.isnot(None)).all()
    out: List[Dict[str, Any]] = []
    for t in rows:
        try:
            inner = json.loads(t.chat_json or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(inner, dict):
            continue
        meta = inner.get("meta")
        if isinstance(meta, dict) and meta.get("pinned") is True:
            if not _thread_archived(t):
                out.append(_thread_to_sidebar_item(t))
    return out


@router.get("/api/v1/chats/")
async def chats_list(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    page: Optional[int] = Query(1, ge=1),
    include_folders: bool = Query(False),
    include_pinned: bool = Query(False),
):
    del include_folders, include_pinned
    # Include threads linked to a UI chat id, saved snapshots, or at least one message
    # (older rows may have NULL openwebui_chat_id after DB migrations).
    thread_ids_with_messages = [r[0] for r in db.query(Message.thread_id).distinct().all()]
    filters = [
        Thread.openwebui_chat_id.isnot(None),
        Thread.chat_json.isnot(None),
    ]
    if thread_ids_with_messages:
        filters.append(Thread.id.in_(thread_ids_with_messages))
    q = db.query(Thread).filter(or_(*filters)).order_by(Thread.updated_at.desc())
    offset = (page - 1) * _PER_PAGE
    rows = q.offset(offset).limit(_PER_PAGE).all()
    return [_thread_to_sidebar_item(t) for t in rows if not _thread_archived(t)]


@router.get("/api/v1/chats/{chat_id}")
async def chats_get_by_id(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        raise HTTPException(status_code=404, detail="Not Found")

    inner = _load_inner_chat(t, db, settings, chat_id)
    # Outer envelope id must match what the client requested (UUID path or openwebui id).
    return {"id": chat_id, "chat": inner, "tasks": []}


@router.post("/api/v1/chats/new")
async def chats_create(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    chat = body.get("chat")
    if not isinstance(chat, dict):
        raise HTTPException(status_code=400, detail="chat object required")
    cid = chat.get("id")
    if not cid or not isinstance(cid, str):
        raise HTTPException(status_code=400, detail="chat.id required")

    t = db.query(Thread).filter(Thread.openwebui_chat_id == cid).first()
    if not t:
        t = Thread(openwebui_chat_id=cid, title=str(chat.get("title") or "New Chat")[:512])
        db.add(t)
        db.flush()

    title = chat.get("title")
    if isinstance(title, str) and title.strip():
        t.title = title.strip()[:512]
    t.chat_json = json.dumps(chat)
    t.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(t)
    return {"id": cid}


@router.post("/api/v1/chats/{chat_id}")
async def chats_update(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    chat_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    inner = body.get("chat")
    if not isinstance(inner, dict):
        raise HTTPException(status_code=400, detail="chat object required")

    t = _find_thread(db, chat_id)
    if not t:
        t = Thread(openwebui_chat_id=chat_id, title=str(inner.get("title") or "New Chat")[:512])
        db.add(t)
        db.flush()

    prev: Dict[str, Any] = {}
    if t.chat_json:
        try:
            prev = json.loads(t.chat_json)
            if not isinstance(prev, dict):
                prev = {}
        except json.JSONDecodeError:
            prev = {}

    merged = {**prev, **inner}
    merged["id"] = chat_id
    if isinstance(merged.get("title"), str) and merged["title"].strip():
        t.title = merged["title"].strip()[:512]

    t.chat_json = json.dumps(merged)
    t.updated_at = datetime.utcnow()
    db.commit()
    return {"id": chat_id, "chat": merged}


@router.delete("/api/v1/chats/{chat_id}")
async def chats_delete(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        raise HTTPException(status_code=404, detail="Not Found")
    db.delete(t)
    db.commit()
    return True


@router.get("/api/v1/chats/{chat_id}/tags")
async def chats_get_tags(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        return []
    inner = _load_inner_chat(t, db, settings, chat_id)
    return _normalize_tag_list(inner.get("tags"))


@router.post("/api/v1/chats/{chat_id}/tags")
async def chats_add_tag(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(status_code=400, detail="name required")
    name = name.strip()

    t = _find_thread(db, chat_id)
    if not t:
        t = Thread(openwebui_chat_id=chat_id, title="New Chat")
        db.add(t)
        db.flush()

    inner = _load_inner_chat(t, db, settings, chat_id)
    tags = _normalize_tag_list(inner.get("tags"))
    if not any(x["name"].lower() == name.lower() for x in tags):
        tags.append({"name": name})
    inner["tags"] = tags
    _persist_inner(db, t, inner, chat_id)
    return {"name": name}


@router.delete("/api/v1/chats/{chat_id}/tags")
async def chats_delete_tag(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(status_code=400, detail="name required")
    name = name.strip()

    t = _find_thread(db, chat_id)
    if not t:
        raise HTTPException(status_code=404, detail="Not Found")

    inner = _load_inner_chat(t, db, settings, chat_id)
    tags = _normalize_tag_list(inner.get("tags"))
    inner["tags"] = [x for x in tags if x["name"].lower() != name.lower()]
    _persist_inner(db, t, inner, chat_id)
    return True


@router.get("/api/v1/chats/{chat_id}/pinned")
async def chats_get_pinned(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        return False
    inner = _load_inner_chat(t, db, settings, chat_id)
    meta = inner.get("meta")
    if isinstance(meta, dict) and meta.get("pinned") is True:
        return True
    return False


@router.post("/api/v1/chats/{chat_id}/pin")
async def chats_toggle_pin(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        t = Thread(openwebui_chat_id=chat_id, title="New Chat")
        db.add(t)
        db.flush()

    inner = _load_inner_chat(t, db, settings, chat_id)
    meta = inner.get("meta")
    if not isinstance(meta, dict):
        meta = {}
    pinned = bool(meta.get("pinned"))
    meta["pinned"] = not pinned
    inner["meta"] = meta
    _persist_inner(db, t, inner, chat_id)
    return {"pinned": meta["pinned"]}


@router.post("/api/v1/chats/{chat_id}/archive")
async def chats_archive(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
):
    t = _find_thread(db, chat_id)
    if not t:
        raise HTTPException(status_code=404, detail="Not Found")
    inner = _load_inner_chat(t, db, settings, chat_id)
    meta = inner.get("meta")
    if not isinstance(meta, dict):
        meta = {}
    meta["archived"] = True
    inner["meta"] = meta
    _persist_inner(db, t, inner, chat_id)
    return {"id": chat_id}


@router.post("/api/v1/chats/{chat_id}/clone")
async def chats_clone(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    chat_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    src = _find_thread(db, chat_id)
    if not src:
        raise HTTPException(status_code=404, detail="Not Found")

    inner = _load_inner_chat(src, db, settings, chat_id)
    if not isinstance(inner, dict):
        inner = {}
    inner = {**inner}
    new_id = str(uuid.uuid4())
    inner["id"] = new_id
    meta = inner.get("meta")
    if isinstance(meta, dict):
        meta = {**meta, "archived": False, "pinned": False}
    else:
        meta = {"archived": False, "pinned": False}
    inner["meta"] = meta

    new_title = str(inner.get("title") or "New Chat")[:512]
    if isinstance(body.get("title"), str) and body["title"].strip():
        new_title = body["title"].strip()[:512]
    inner["title"] = new_title

    t_new = Thread(openwebui_chat_id=new_id, title=new_title)
    db.add(t_new)
    db.flush()
    t_new.chat_json = json.dumps(inner)
    t_new.updated_at = datetime.utcnow()

    for m in (
        db.query(Message)
        .filter(Message.thread_id == src.id)
        .order_by(Message.created_at.asc())
        .all()
    ):
        db.add(Message(thread_id=t_new.id, role=m.role, content=m.content or ""))

    db.commit()
    return {"id": new_id}


@router.get("/api/tasks/chat/{chat_id}")
async def tasks_get_by_chat(
    _: Annotated[str, Depends(require_auth)],
    chat_id: str,
):
    del chat_id
    return {"task_ids": []}


@router.post("/api/tasks/chat/{chat_id}/stop")
async def tasks_stop_by_chat(
    _: Annotated[str, Depends(require_auth)],
    chat_id: str,
):
    del chat_id
    return {"ok": True}
