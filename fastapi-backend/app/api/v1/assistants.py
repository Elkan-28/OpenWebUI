from datetime import datetime
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import Assistant, get_db
from app.utils.security import require_auth

router = APIRouter()


class AssistantCreate(BaseModel):
    name: str
    description: Optional[str] = None
    system_prompt: Optional[str] = None
    model_id: Optional[str] = None


class AssistantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: Optional[str]
    system_prompt: Optional[str]
    model_id: Optional[str]
    created_at: datetime


@router.get("", response_model=List[AssistantOut])
async def list_assistants(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    return db.query(Assistant).order_by(Assistant.created_at.desc()).all()


@router.post("", response_model=AssistantOut)
async def create_assistant(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    body: AssistantCreate,
):
    a = Assistant(
        name=body.name,
        description=body.description,
        system_prompt=body.system_prompt,
        model_id=body.model_id,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


@router.get("/{assistant_id}", response_model=AssistantOut)
async def get_assistant(
    assistant_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    a = db.query(Assistant).filter(Assistant.id == assistant_id).first()
    if not a:
        raise HTTPException(404, "Assistant not found")
    return a


@router.delete("/{assistant_id}", status_code=204)
async def delete_assistant(
    assistant_id: str,
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
):
    a = db.query(Assistant).filter(Assistant.id == assistant_id).first()
    if not a:
        raise HTTPException(404, "Assistant not found")
    db.delete(a)
    db.commit()
    return None
