from datetime import datetime
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.database import Message, Thread, get_db
from app.utils.security import require_auth

router = APIRouter()


class ThreadCreate(BaseModel):
    title: str = "New chat"


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    role: str = Field(..., pattern="^(user|assistant|system)$")
    content: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    created_at: datetime


@router.get("", response_model=List[ThreadOut])
async def list_threads(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.query(Thread).order_by(Thread.updated_at.desc()).all()
    return rows


@router.post("", response_model=ThreadOut)
async def create_thread(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    body: ThreadCreate,
):
    t = Thread(title=body.title)
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@router.get("/{thread_id}", response_model=ThreadOut)
async def get_thread(
    thread_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    t = db.query(Thread).filter(Thread.id == thread_id).first()
    if not t:
        raise HTTPException(404, "Thread not found")
    return t


@router.get("/{thread_id}/messages", response_model=List[MessageOut])
async def list_messages(
    thread_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    t = db.query(Thread).filter(Thread.id == thread_id).first()
    if not t:
        raise HTTPException(404, "Thread not found")
    return db.query(Message).filter(Message.thread_id == thread_id).order_by(Message.created_at).all()


@router.post("/{thread_id}/messages", response_model=MessageOut)
async def append_message(
    thread_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    body: MessageCreate,
):
    t = db.query(Thread).filter(Thread.id == thread_id).first()
    if not t:
        raise HTTPException(404, "Thread not found")
    m = Message(thread_id=thread_id, role=body.role, content=body.content)
    db.add(m)
    t.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(m)
    return m


@router.delete("/{thread_id}", status_code=204)
async def delete_thread(
    thread_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    t = db.query(Thread).filter(Thread.id == thread_id).first()
    if not t:
        raise HTTPException(404, "Thread not found")
    db.delete(t)
    db.commit()
    return None
