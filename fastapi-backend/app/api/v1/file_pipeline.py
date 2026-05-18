"""Chunked upload, RAG rebuild, chunk listing, file registry (list/get/delete)."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import FileChunk, FileRecord, SessionLocal, get_db
from app.services.chunked_upload_service import ChunkedUploadService
from app.services.file_processing_service import FileProcessingService
from app.services.file_service import FileService
from app.utils.security import require_auth

router = APIRouter(prefix="/files", tags=["files-pipeline"])


class ChunkInitBody(BaseModel):
    filename: str = Field(..., max_length=512)
    content_type: Optional[str] = None
    expected_parts: Optional[int] = Field(None, ge=1)


class ChunkInitResponse(BaseModel):
    upload_id: str
    ttl_minutes: int


@router.get("/")
async def list_uploaded_files(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    skip: int = 0,
    limit: int = 100,
):
    """Open WebUI-compatible file list (`GET /api/v1/files/`)."""
    q = db.query(FileRecord).order_by(FileRecord.created_at.desc())
    rows = q.offset(max(skip, 0)).limit(min(limit, 500)).all()
    out: List[dict] = []
    for rec in rows:
        n_chunks = db.query(FileChunk).filter(FileChunk.file_id == rec.id).count()
        out.append(
            {
                "id": rec.id,
                "filename": rec.filename,
                "name": rec.filename,
                "content_type": rec.content_type,
                "size": rec.size_bytes,
                "parsed": rec.parse_error is None and bool((rec.parsed_content or "").strip()),
                "parse_error": rec.parse_error,
                "meta": {"chunks": n_chunks},
                "created_at": rec.created_at.isoformat() if rec.created_at else None,
            }
        )
    return out


@router.get("/search")
async def search_uploaded_files(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    filename: str = Query("*"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
):
    """Open WebUI file picker search (`GET /api/v1/files/search`)."""
    q = db.query(FileRecord).order_by(FileRecord.created_at.desc())
    pat = (filename or "*").strip()
    if pat and pat != "*":
        term = pat.replace("*", "%")
        if "%" not in term:
            term = f"%{term}%"
        q = q.filter(FileRecord.filename.ilike(term))
    rows = q.offset(skip).limit(limit).all()
    out: List[dict] = []
    for rec in rows:
        n_chunks = db.query(FileChunk).filter(FileChunk.file_id == rec.id).count()
        out.append(
            {
                "id": rec.id,
                "filename": rec.filename,
                "name": rec.filename,
                "content_type": rec.content_type,
                "size": rec.size_bytes,
                "parsed": rec.parse_error is None and bool((rec.parsed_content or "").strip()),
                "parse_error": rec.parse_error,
                "meta": {
                    "chunks": n_chunks,
                    "content_type": rec.content_type,
                    "size": rec.size_bytes,
                },
                "created_at": rec.created_at.isoformat() if rec.created_at else None,
            }
        )
    return out


@router.get("/{file_id}/process/status")
async def get_file_process_status(
    file_id: str,
    _: Annotated[str, Depends(require_auth)],
    stream: bool = Query(False),
):
    """
    Open WebUI calls this after `POST /api/v1/files/` when `stream=true`.
    Yields SSE lines `data: {"status": "pending|completed|failed|not_found"}` until completed or failed.
    """
    if SessionLocal is None:
        raise HTTPException(status_code=503, detail="database not configured")

    s0 = SessionLocal()
    try:
        rec = s0.query(FileRecord).filter(FileRecord.id == file_id).first()
    finally:
        s0.close()

    if not rec:
        raise HTTPException(status_code=404, detail="file not found")

    if not stream:
        return {"status": "failed" if rec.parse_error else "completed"}

    async def event_stream() -> AsyncIterator[str]:
        for _ in range(120):
            session = SessionLocal()
            try:
                row = session.query(FileRecord).filter(FileRecord.id == file_id).first()
                if not row:
                    yield f'data: {json.dumps({"status": "not_found"})}\n\n'
                    return
                if row.parse_error:
                    yield f'data: {json.dumps({"status": "failed", "error": row.parse_error})}\n\n'
                    return
                n = session.query(FileChunk).filter(FileChunk.file_id == file_id).count()
                if n > 0:
                    yield f'data: {json.dumps({"status": "completed"})}\n\n'
                    return
            finally:
                session.close()
            yield f'data: {json.dumps({"status": "pending"})}\n\n'
            await asyncio.sleep(1)
        yield f'data: {json.dumps({"status": "completed"})}\n\n'

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/{file_id:uuid}")
async def get_uploaded_file(
    file_id: UUID,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    fid = str(file_id)
    rec = db.query(FileRecord).filter(FileRecord.id == fid).first()
    if not rec:
        raise HTTPException(404, "file not found")
    return {
        "id": rec.id,
        "filename": rec.filename,
        "name": rec.filename,
        "content_type": rec.content_type,
        "size": rec.size_bytes,
        "meta": {"content_type": rec.content_type},
        "data": {"content": rec.parsed_content or ""},
        "parsed": rec.parse_error is None,
        "parse_error": rec.parse_error,
    }


@router.delete("/{file_id:uuid}")
async def delete_uploaded_file(
    file_id: UUID,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    fid = str(file_id)
    rec = db.query(FileRecord).filter(FileRecord.id == fid).first()
    if not rec:
        raise HTTPException(404, "file not found")
    fs = FileService(settings)
    db.query(FileChunk).filter(FileChunk.file_id == fid).delete()
    db.delete(rec)
    db.commit()
    fs.delete_path(Path(rec.path))
    return {"ok": True}


@router.post("/chunk/init", response_model=ChunkInitResponse)
async def chunk_upload_init(
    _: Annotated[str, Depends(require_auth)],
    body: ChunkInitBody,
    settings: Annotated[Settings, Depends(get_settings)],
):
    svc = ChunkedUploadService(settings)
    uid = svc.create_session(body.filename, body.content_type, body.expected_parts)
    return ChunkInitResponse(upload_id=uid, ttl_minutes=settings.CHUNK_UPLOAD_SESSION_TTL_MIN)


@router.post("/chunk/{upload_id}/part")
async def chunk_upload_part(
    upload_id: str,
    _: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
    part_index: int = Form(..., ge=0),
    file: UploadFile = File(...),
):
    svc = ChunkedUploadService(settings)
    data = await file.read()
    try:
        svc.write_part(upload_id, part_index, data)
    except FileNotFoundError:
        raise HTTPException(404, "upload session not found")
    except ValueError as e:
        raise HTTPException(413, str(e))
    return {"ok": True, "part_index": part_index, "bytes": len(data)}


@router.post("/chunk/{upload_id}/complete")
async def chunk_upload_complete(
    upload_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    process_rag: bool = True,
):
    chunk_svc = ChunkedUploadService(settings)
    try:
        raw, filename, content_type = chunk_svc.assemble(upload_id)
    except FileNotFoundError:
        raise HTTPException(404, "upload session not found")

    fs = FileService(settings)
    max_b = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(raw) > max_b:
        chunk_svc.cleanup_session(upload_id)
        raise HTTPException(413, f"Assembled file exceeds {settings.MAX_UPLOAD_MB} MB")

    file_id, path = fs.save_upload(filename, raw, content_type)
    rec = FileRecord(
        id=file_id,
        filename=filename,
        path=str(path),
        content_type=content_type,
        size_bytes=len(raw),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    chunk_svc.cleanup_session(upload_id)

    if process_rag:
        fps = FileProcessingService(settings)
        rec = await fps.process_file_record(db, file_id)

    return {
        "id": rec.id,
        "filename": rec.filename,
        "size": rec.size_bytes,
        "parse_error": rec.parse_error,
        "chunks": db.query(FileChunk).filter(FileChunk.file_id == rec.id).count(),
    }


@router.post("/{file_id}/rag/rebuild")
async def rag_rebuild(
    file_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    fps = FileProcessingService(settings)
    try:
        rec = await fps.process_file_record(db, file_id)
    except ValueError:
        raise HTTPException(404, "file not found")
    n = db.query(FileChunk).filter(FileChunk.file_id == file_id).count()
    return {"id": rec.id, "chunks": n, "parse_error": rec.parse_error}


@router.get("/{file_id}/chunks", response_model=List[dict])
async def list_file_chunks(
    file_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
    offset: int = 0,
):
    rows = (
        db.query(FileChunk)
        .filter(FileChunk.file_id == file_id)
        .order_by(FileChunk.position)
        .offset(offset)
        .limit(min(limit, 200))
        .all()
    )
    return [
        {
            "id": r.id,
            "position": r.position,
            "char_start": r.char_start,
            "char_end": r.char_end,
            "content_preview": (r.content[:200] + "…") if len(r.content) > 200 else r.content,
            "has_embedding": bool(r.embedding_json),
        }
        for r in rows
    ]
