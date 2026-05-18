from typing import Annotated, Any, Dict, List

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.utils.security import require_auth

router = APIRouter()


@router.get("", response_model=Dict[str, Any])
async def list_models(
    _: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Minimal OpenAI-style model list."""
    mid = settings.QWEN_MODEL
    data: List[Dict[str, Any]] = [
        {
            "id": mid,
            "name": mid,
            "object": "model",
            "owned_by": "qwen",
        }
    ]
    return {"object": "list", "data": data}
