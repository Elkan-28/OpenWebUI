from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import FileRecord, get_db
from app.database.models import SessionLocal
from app.services.file_processing_service import FileProcessingService
from app.services.file_service import FileService
from app.utils.document_parser import parse_document
from app.utils.security import require_auth
from app.utils.text_clean import clean_text

router = APIRouter()


async def _process_rag_bg(file_id: str) -> None:
    s = SessionLocal()
    try:
        await FileProcessingService().process_file_record(s, file_id)
    finally:
        s.close()


@router.post("")
async def upload_file(
    background_tasks: BackgroundTasks,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    process_rag: bool = False,
    file: UploadFile = File(...),
):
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
    if process_rag:
        background_tasks.add_task(_process_rag_bg, rec.id)
    return {
        "id": rec.id,
        "filename": rec.filename,
        "content_type": rec.content_type,
        "size": rec.size_bytes,
        "parsed": err is None,
        "parse_error": err,
    }
