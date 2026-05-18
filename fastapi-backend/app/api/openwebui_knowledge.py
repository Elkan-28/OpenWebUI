"""
Open WebUI workspace knowledge APIs backed by SQLite (`knowledge_collections` + `files`).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import FileRecord, KnowledgeCollection, get_db
from app.utils.security import require_auth

router = APIRouter()

_PAGE_SIZE = 30


def _load_ids(raw: str) -> List[str]:
    try:
        data = json.loads(raw or "[]")
        return [str(x) for x in data] if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _dump_ids(ids: List[str]) -> str:
    return json.dumps(ids)


def _load_grants(raw: str) -> List[Any]:
    try:
        data = json.loads(raw or "[]")
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _file_dict(rec: FileRecord) -> Dict[str, Any]:
    ts = int(rec.created_at.timestamp()) if rec.created_at else 0
    return {
        "id": rec.id,
        "name": rec.filename,
        "filename": rec.filename,
        "meta": {"name": rec.filename, "size": rec.size_bytes},
        "data": {"content": (rec.parsed_content or "")[:500_000]},
        "updated_at": ts,
        "created_at": ts,
    }


def _build_files(db: Session, file_ids: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for fid in file_ids:
        rec = db.query(FileRecord).filter(FileRecord.id == fid).first()
        if rec:
            out.append(_file_dict(rec))
    return out


def _row_to_detail(db: Session, row: KnowledgeCollection) -> Dict[str, Any]:
    ids = _load_ids(row.file_ids_json)
    files = _build_files(db, ids)
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description or "",
        "data": {"file_ids": ids},
        "files": files,
        "access_grants": _load_grants(row.access_grants_json),
        "write_access": True,
    }


def _row_to_list_item(row: KnowledgeCollection) -> Dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description or "",
        "updated_at": int(row.updated_at.timestamp()) if row.updated_at else 0,
        "created_at": int(row.created_at.timestamp()) if row.created_at else 0,
    }


@router.post("/api/v1/knowledge/create")
async def knowledge_create(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name required")
    desc = (body.get("description") or "").strip()
    grants = body.get("access_grants")
    if not isinstance(grants, list):
        grants = []
    kid = str(uuid.uuid4())
    row = KnowledgeCollection(
        id=kid,
        name=name[:512],
        description=desc,
        file_ids_json="[]",
        access_grants_json=json.dumps(grants),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _row_to_detail(db, row)


@router.get("/api/v1/knowledge/search")
async def knowledge_search(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    page: Optional[int] = Query(1, ge=1),
):
    del view_option
    q = db.query(KnowledgeCollection).order_by(KnowledgeCollection.updated_at.desc())
    if query and query.strip():
        term = f"%{query.strip().lower()}%"
        q = q.filter(
            or_(
                KnowledgeCollection.name.ilike(term),
                KnowledgeCollection.description.ilike(term),
            )
        )
    offset = (page - 1) * _PAGE_SIZE
    total = q.count()
    rows = q.offset(offset).limit(_PAGE_SIZE).all()
    return {"items": [_row_to_list_item(r) for r in rows], "total": total}


@router.get("/api/v1/knowledge/search/files")
async def knowledge_search_files(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    order_by: Optional[str] = Query(None, alias="order_by"),
    direction: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    """Global file search for knowledge pickers (name match)."""
    del view_option, order_by, direction
    fq = db.query(FileRecord).order_by(FileRecord.created_at.desc())
    if query and query.strip():
        term = f"%{query.strip().lower()}%"
        fq = fq.filter(FileRecord.filename.ilike(term))
    offset = (page - 1) * _PAGE_SIZE
    total = fq.count()
    rows = fq.offset(offset).limit(_PAGE_SIZE).all()
    items = []
    for rec in rows:
        items.append(
            {
                "id": rec.id,
                "filename": rec.filename,
                "description": (rec.parse_error or "")[:500],
                "meta": {"name": rec.filename, "size": rec.size_bytes},
            }
        )
    return {"items": items, "total": total}


@router.get("/api/v1/knowledge/")
async def knowledge_list(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    page: Optional[int] = Query(1, ge=1),
):
    q = db.query(KnowledgeCollection).order_by(KnowledgeCollection.updated_at.desc())
    offset = (page - 1) * _PAGE_SIZE
    total = q.count()
    rows = q.offset(offset).limit(_PAGE_SIZE).all()
    return {"items": [_row_to_list_item(r) for r in rows], "total": total}


@router.post("/api/v1/knowledge/reindex")
async def knowledge_reindex(_: Annotated[str, Depends(require_auth)]):
    return {"ok": True}


@router.get("/api/v1/knowledge/{kid}")
async def knowledge_get_by_id(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    return _row_to_detail(db, row)


@router.get("/api/v1/knowledge/{kid}/files")
async def knowledge_files_list(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    order_by: Optional[str] = Query(None, alias="order_by"),
    direction: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    del view_option, order_by, direction
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    ids = _load_ids(row.file_ids_json)
    files = _build_files(db, ids)
    if query and query.strip():
        qlow = query.strip().lower()
        files = [f for f in files if qlow in (f.get("name") or "").lower()]
    total = len(files)
    offset = (page - 1) * _PAGE_SIZE
    page_items = files[offset : offset + _PAGE_SIZE]
    return {"items": page_items, "total": total}


@router.post("/api/v1/knowledge/{kid}/update")
async def knowledge_update(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    if isinstance(body.get("name"), str) and body["name"].strip():
        row.name = body["name"].strip()[:512]
    if isinstance(body.get("description"), str):
        row.description = body["description"]
    if isinstance(body.get("access_grants"), list):
        row.access_grants_json = json.dumps(body["access_grants"])
    data = body.get("data")
    if isinstance(data, dict) and isinstance(data.get("file_ids"), list):
        row.file_ids_json = _dump_ids([str(x) for x in data["file_ids"]])
    row.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(row)
    return _row_to_detail(db, row)


@router.post("/api/v1/knowledge/{kid}/access/update")
async def knowledge_access_update(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    grants = body.get("access_grants")
    if isinstance(grants, list):
        row.access_grants_json = json.dumps(grants)
    row.updated_at = datetime.utcnow()
    db.commit()
    return _row_to_detail(db, row)


@router.post("/api/v1/knowledge/{kid}/file/add")
async def knowledge_file_add(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    fid = body.get("file_id")
    if not fid:
        raise HTTPException(status_code=400, detail="file_id required")
    fid = str(fid)
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    rec = db.query(FileRecord).filter(FileRecord.id == fid).first()
    if not rec:
        raise HTTPException(status_code=404, detail="file not found")
    ids = _load_ids(row.file_ids_json)
    if fid not in ids:
        ids.append(fid)
    row.file_ids_json = _dump_ids(ids)
    row.updated_at = datetime.utcnow()
    db.commit()
    return _row_to_detail(db, row)


@router.post("/api/v1/knowledge/{kid}/file/update")
async def knowledge_file_update(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    _ = body
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    return _row_to_detail(db, row)


@router.post("/api/v1/knowledge/{kid}/file/remove")
async def knowledge_file_remove(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    fid = body.get("file_id")
    if not fid:
        raise HTTPException(status_code=400, detail="file_id required")
    fid = str(fid)
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    ids = [x for x in _load_ids(row.file_ids_json) if x != fid]
    row.file_ids_json = _dump_ids(ids)
    row.updated_at = datetime.utcnow()
    db.commit()
    return _row_to_detail(db, row)


@router.post("/api/v1/knowledge/{kid}/reset")
async def knowledge_reset(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    row.file_ids_json = "[]"
    row.updated_at = datetime.utcnow()
    db.commit()
    return _row_to_detail(db, row)


@router.delete("/api/v1/knowledge/{kid}/delete")
async def knowledge_delete(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    db.delete(row)
    db.commit()
    return True


@router.get("/api/v1/knowledge/{kid}/export")
async def knowledge_export(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    kid: str,
):
    row = db.query(KnowledgeCollection).filter(KnowledgeCollection.id == kid).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not Found")
    return _row_to_detail(db, row)
