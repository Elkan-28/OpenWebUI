"""
Routes expected by Open WebUI frontend: /api/models, /api/chat/completions, uploads, etc.
"""

from typing import Annotated, Any, Dict

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import FileRecord, get_db
from app.services.chat_service import ChatOrchestrator
from app.services.dashscope_service import DashScopeError
from app.services.file_processing_service import FileProcessingService
from app.services.file_service import FileService
from app.utils.document_parser import parse_document
from app.utils.text_clean import clean_text
from app.utils.security import require_auth

router = APIRouter()


async def _process_rag_background(file_id: str) -> None:
    from app.database.models import SessionLocal

    s = SessionLocal()
    try:
        await FileProcessingService().process_file_record(s, file_id)
    finally:
        s.close()


def _model_entry(settings: Settings) -> Dict[str, Any]:
    mid = settings.QWEN_MODEL
    return {
        "id": mid,
        "object": "model",
        "name": mid,
        "owned_by": "qwen",
        "openai": {"id": mid},
    }


@router.get("/api/models")
async def openwebui_list_models(
    _: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Open WebUI `getModels` expects `{ data: [...] }`."""
    return {"object": "list", "data": [_model_entry(settings)]}


@router.get("/api/models/base")
async def openwebui_list_models_base(
    _: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    return {"object": "list", "data": [_model_entry(settings)]}


@router.post("/api/chat/completions")
@router.post("/api/v1/chat/completions")
@router.post("/api/chat")
async def openwebui_chat_completions(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[str, Depends(require_auth)],
):
    """
    Accepts Open WebUI payload: messages, model, stream, chat_id, files, tool_ids, ...
    Forwards OpenAI-compatible subset to Qwen after injecting file context.
    """
    try:
        body: Dict[str, Any] = await request.json()
    except Exception as e:
        raise HTTPException(400, f"Invalid JSON: {e}") from e
    orch = ChatOrchestrator(db)
    try:
        return await orch.complete(body)
    except DashScopeError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e)) from e


@router.post("/api/uploads")
@router.post("/api/v1/files/")
async def openwebui_upload(
    background_tasks: BackgroundTasks,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    process: bool = Query(False, description="Open WebUI file upload uses this name"),
    process_rag: bool = Query(False),
    file: UploadFile = File(...),
):
    """
    Multipart upload + text extraction (pdf, docx, xlsx, pptx, txt, md, ...).
    Returns `id` for use in chat `files` array.
    """
    data = await file.read()
    fs = FileService(settings)
    max_b = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(data) > max_b:
        raise HTTPException(413, f"File too large (max {settings.MAX_UPLOAD_MB} MB)")

    file_id, path = fs.save_upload(file.filename or "upload", data, file.content_type)
    text, err = parse_document(file.filename or "upload", data, settings.MAX_PARSED_CHARS_PER_FILE)
    cleaned = clean_text(text) if text else ""
    rec = FileRecord(
        id=file_id,
        filename=file.filename or "upload",
        path=str(path),
        content_type=file.content_type,
        size_bytes=len(data),
        parsed_content=cleaned if not err else None,
        parse_error=err,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    if process or process_rag:
        background_tasks.add_task(_process_rag_background, rec.id)
    return {
        "id": rec.id,
        "filename": rec.filename,
        "content_type": rec.content_type,
        "size": rec.size_bytes,
        "parsed": err is None,
        "parse_error": err,
        "meta": {"chars": len(text) if text else 0},
    }
