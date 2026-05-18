"""Open WebUI–style code execution endpoint."""

from typing import Annotated, Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.services.code_service import CodeService
from app.utils.security import require_auth

router = APIRouter(prefix="/utils", tags=["utils"])


class CodeExecuteBody(BaseModel):
    code: str = Field(..., min_length=1, max_length=200_000)
    timeout_sec: Optional[int] = Field(None, ge=1, le=300)


class CodeFormatBody(BaseModel):
    code: str = Field(default="", max_length=200_000)


@router.post("/code/format")
async def format_python_code(
    body: CodeFormatBody,
    _: Annotated[str, Depends(require_auth)],
) -> Dict[str, Any]:
    """Open WebUI `formatPythonCode` — no formatter bundled; return code unchanged."""
    return {"code": body.code}


@router.post("/code/execute")
async def execute_code(
    body: CodeExecuteBody,
    _: Annotated[str, Depends(require_auth)],
) -> Dict[str, Any]:
    svc = CodeService()
    return await svc.execute_python(body.code, timeout_sec=body.timeout_sec)
