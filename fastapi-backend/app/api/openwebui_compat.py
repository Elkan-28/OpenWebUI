"""
Minimal Open WebUI frontend compatibility: /api/config, auth stubs, user settings.

The full Open WebUI server exposes dozens of config keys; we return a safe subset so
the Svelte app can boot against this FastAPI backend. Socket.IO is not implemented here —
use PUBLIC_WEBUI_ENABLE_SOCKET=false on the frontend when the API has no Socket.IO server.
"""

from __future__ import annotations

import base64
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Dict, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import FileRecord, get_db
from app.services.file_service import FileService
from app.utils.document_parser import parse_document
from app.utils.security import require_auth
from app.utils.text_clean import clean_text

router = APIRouter()

# In-memory Open WebUI "functions" (admin workspace); reset on process restart.
_FUNCTIONS_STORE: Dict[str, Dict[str, Any]] = {}
_FUNCTIONS_VALVES: Dict[str, Dict[str, Any]] = {}
_FUNCTIONS_USER_VALVES: Dict[str, Dict[str, Any]] = {}

_TOOLS_STORE: Dict[str, Dict[str, Any]] = {}
_TOOLS_VALVES: Dict[str, Dict[str, Any]] = {}
_TOOLS_USER_VALVES: Dict[str, Dict[str, Any]] = {}

# Chat rating / evaluation feedback; in-memory only (lost on restart).
_EVAL_FEEDBACK_STORE: Dict[str, Dict[str, Any]] = {}


def _function_response(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": rec["id"],
        "name": rec.get("name", ""),
        "meta": rec.get("meta") if isinstance(rec.get("meta"), dict) else {},
        "content": rec.get("content", ""),
        "is_active": bool(rec.get("is_active", True)),
        "is_global": bool(rec.get("is_global", False)),
    }


def _functions_list_payload() -> list[Dict[str, Any]]:
    rows = sorted(_FUNCTIONS_STORE.values(), key=lambda r: (r.get("name") or r["id"]).lower())
    return [_function_response(r) for r in rows]


def _tool_response(rec: Dict[str, Any]) -> Dict[str, Any]:
    ag = rec.get("access_grants")
    if not isinstance(ag, list):
        ag = []
    return {
        "id": rec["id"],
        "name": rec.get("name", ""),
        "meta": rec.get("meta") if isinstance(rec.get("meta"), dict) else {},
        "content": rec.get("content", ""),
        "access_grants": ag,
        "write_access": bool(rec.get("write_access", True)),
        "user_id": rec.get("user_id", ""),
        "user": rec.get("user"),
    }


def _tools_list_payload() -> list[Dict[str, Any]]:
    rows = sorted(_TOOLS_STORE.values(), key=lambda r: (r.get("name") or r["id"]).lower())
    return [_tool_response(r) for r in rows]


# Minimal 1×1 PNG so `/static/favicon.png` works without shipping full static assets.
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

_DEFAULT_MODEL_AVATAR_PATH = Path(__file__).resolve().parent.parent / "static" / "default_model_avatar.png"


@lru_cache(maxsize=1)
def _default_model_profile_png() -> bytes:
    """Sinopharm / 国药 default logo for model profile `<img>` requests."""
    if _DEFAULT_MODEL_AVATAR_PATH.is_file():
        return _DEFAULT_MODEL_AVATAR_PATH.read_bytes()
    return _TINY_PNG


def _avatar_letter(label: str) -> str:
    for ch in (label or "").strip():
        if ch.isalnum():
            return ch.upper()
    return "?"


def _svg_rounded_avatar(label: str) -> bytes:
    """Placeholder avatar for `<img src=...>` (no auth header on image requests)."""
    ch = _avatar_letter(label)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">'
        '<rect fill="#4f46e5" width="128" height="128" rx="24"/>'
        f'<text x="64" y="64" font-size="56" fill="white" text-anchor="middle" '
        'font-family="system-ui,sans-serif" dominant-baseline="central">'
        f"{ch}</text></svg>"
    )
    return svg.encode("utf-8")


# Feature flags referenced by the Svelte app (missing keys can cause runtime errors).
# --- Minimal JSON for admin / settings pages (no persistence) ---
_LDAP_SERVER_STUB: Dict[str, Any] = {
    "label": "",
    "host": "",
    "port": "",
    "attribute_for_mail": "mail",
    "attribute_for_username": "uid",
    "app_dn": "",
    "app_dn_password": "",
    "search_base": "",
    "search_filters": "",
    "use_tls": False,
    "certificate_path": "",
    "ciphers": "",
}

_AUDIO_CONFIG_STUB: Dict[str, Any] = {
    "tts": {
        "OPENAI_API_BASE_URL": "",
        "OPENAI_API_KEY": "",
        "OPENAI_PARAMS": {},
        "API_KEY": "",
        "ENGINE": "",
        "MODEL": "",
        "VOICE": "",
        "SPLIT_ON": "",
        "AZURE_SPEECH_REGION": "",
        "AZURE_SPEECH_BASE_URL": "",
        "AZURE_SPEECH_OUTPUT_FORMAT": "",
        "MISTRAL_API_KEY": "",
        "MISTRAL_API_BASE_URL": "",
    },
    "stt": {
        "OPENAI_API_BASE_URL": "",
        "OPENAI_API_KEY": "",
        "ENGINE": "",
        "MODEL": "",
        "SUPPORTED_CONTENT_TYPES": [],
        "WHISPER_MODEL": "",
        "AZURE_API_KEY": "",
        "AZURE_REGION": "",
        "AZURE_LOCALES": "",
        "AZURE_BASE_URL": "",
        "AZURE_MAX_SPEAKERS": "",
        "DEEPGRAM_API_KEY": "",
        "MISTRAL_API_KEY": "",
        "MISTRAL_API_BASE_URL": "",
        "MISTRAL_USE_CHAT_COMPLETIONS": False,
    },
}

_IMAGES_ADMIN_CONFIG_STUB: Dict[str, Any] = {
    "ENABLE_IMAGE_GENERATION": False,
    "COMFYUI_WORKFLOW": "",
    "COMFYUI_WORKFLOW_NODES": [],
}

_EMBEDDING_CONFIG_STUB: Dict[str, Any] = {
    "RAG_EMBEDDING_ENGINE": "",
    "RAG_EMBEDDING_MODEL": "",
    "RAG_EMBEDDING_BATCH_SIZE": 1,
    "ENABLE_ASYNC_EMBEDDING": True,
    "RAG_EMBEDDING_CONCURRENT_REQUESTS": 0,
    "openai_config": {"key": "", "url": ""},
    "ollama_config": {"key": "", "url": ""},
    "azure_openai_config": {"key": "", "url": "", "version": ""},
}

_RAG_CONFIG_STUB: Dict[str, Any] = {
    "ALLOWED_FILE_EXTENSIONS": [],
    "DOCLING_PARAMS": {},
    "MINERU_PARAMS": {},
    "web": {
        "WEB_SEARCH_DOMAIN_FILTER_LIST": [],
        "YOUTUBE_LOADER_LANGUAGE": [],
        "FIRECRAWL_TIMEOUT": 0,
        "PLAYWRIGHT_TIMEOUT": 0,
    },
}

_CODE_EXEC_STUB: Dict[str, Any] = {
    "ENABLE_CODE_EXECUTION": True,
    "CODE_EXECUTION_ENGINE": "pyodide",
    "CODE_EXECUTION_JUPYTER_URL": "",
    "CODE_EXECUTION_JUPYTER_AUTH": "",
    "CODE_EXECUTION_JUPYTER_AUTH_PASSWORD": "",
    "CODE_EXECUTION_JUPYTER_AUTH_TOKEN": "",
    "CODE_EXECUTION_JUPYTER_TIMEOUT": 60,
    "ENABLE_CODE_INTERPRETER": False,
    "CODE_INTERPRETER_ENGINE": "",
    "CODE_INTERPRETER_JUPYTER_URL": "",
    "CODE_INTERPRETER_JUPYTER_AUTH": "",
    "CODE_INTERPRETER_JUPYTER_AUTH_PASSWORD": "",
    "CODE_INTERPRETER_JUPYTER_AUTH_TOKEN": "",
    "CODE_INTERPRETER_JUPYTER_TIMEOUT": 60,
    "CODE_INTERPRETER_PROMPT_TEMPLATE": "",
}

_TASK_CONFIG_STUB: Dict[str, Any] = {
    "TASK_MODEL": "",
    "TASK_MODEL_EXTERNAL": "",
    "ENABLE_TITLE_GENERATION": True,
    "TITLE_GENERATION_PROMPT_TEMPLATE": "",
    "ENABLE_FOLLOW_UP_GENERATION": True,
    "FOLLOW_UP_GENERATION_PROMPT_TEMPLATE": "",
    "IMAGE_PROMPT_GENERATION_PROMPT_TEMPLATE": "",
    "ENABLE_AUTOCOMPLETE_GENERATION": True,
    "AUTOCOMPLETE_GENERATION_INPUT_MAX_LENGTH": -1,
    "TAGS_GENERATION_PROMPT_TEMPLATE": "",
    "ENABLE_TAGS_GENERATION": True,
    "ENABLE_SEARCH_QUERY_GENERATION": True,
    "ENABLE_RETRIEVAL_QUERY_GENERATION": True,
    "QUERY_GENERATION_PROMPT_TEMPLATE": "",
    "TOOLS_FUNCTION_CALLING_PROMPT_TEMPLATE": "",
    "VOICE_MODE_PROMPT_TEMPLATE": "",
}

_MODELS_CONFIG_STUB: Dict[str, Any] = {
    "DEFAULT_MODELS": "",
    "DEFAULT_PINNED_MODELS": "",
    "MODEL_ORDER_LIST": [],
    "DEFAULT_MODEL_METADATA": None,
    "DEFAULT_MODEL_PARAMS": {},
}

_EVALUATIONS_CONFIG_STUB: Dict[str, Any] = {
    "ENABLE_EVALUATION_ARENA_MODELS": False,
    "EVALUATION_ARENA_MODELS": [],
}

_OPENWEBUI_FEATURES: Dict[str, Any] = {
    "enable_websocket": False,
    "enable_community_sharing": False,
    "enable_direct_connections": False,
    "enable_ldap": False,
    "enable_signup_password_confirmation": False,
    "auth_trusted_header": False,
    "auth": False,
    "enable_login_form": False,
    "enable_signup": False,
    "enable_notes": False,
    "enable_automations": False,
    "enable_calendar": False,
    "enable_folders": True,
    "enable_channels": False,
    "enable_user_status": False,
    "enable_public_active_users_count": False,
    "enable_version_update_check": False,
    "enable_admin_analytics": False,
    "enable_api_keys": True,
    "enable_message_rating": True,
    "folder_max_file_count": "",
}


def _permissions() -> dict:
    return {
        "chat": {
            "temporary": True,
            "controls": True,
            "system_prompt": True,
            "params": True,
            "export": True,
            "tts": True,
            "rate_response": True,
            "continue_response": True,
            "regenerate_response": True,
            "delete_message": True,
            "edit": True,
        },
        "features": {
            "api_keys": True,
            "notes": True,
            "channels": True,
            "folders": True,
            "calendar": True,
            "automations": True,
        },
    }


def _session_user(settings: Settings, email: str, token: str) -> dict:
    return {
        "id": "compat-user",
        "name": email.split("@")[0] if "@" in email else email or "User",
        "email": email or "user@local",
        "role": "admin",
        "token": token,
        "permissions": _permissions(),
        "profile_image_url": None,
    }


def _issue_token(settings: Settings) -> str:
    t = settings.API_BEARER_TOKEN.strip()
    return t if t else "compat-dev-token"


class SignInBody(BaseModel):
    email: str = Field(..., min_length=1, max_length=256)
    password: str = Field(default="")


class TimezoneBody(BaseModel):
    timezone: str = Field(default="")


@router.get("/api/config")
async def openwebui_get_config(settings: Annotated[Settings, Depends(get_settings)]):
    """Unauthenticated bootstrap config (Open WebUI GET /api/config)."""
    return {
        "name": settings.APP_NAME,
        "version": "0.0.0-compat",
        "default_locale": "",
        "default_models": None,
        "default_prompt_suggestions": [],
        "features": dict(_OPENWEBUI_FEATURES),
        "metadata": {
            "login_footer": "",
            "welcome_title": "",
            "auth_logo_position": "center",
        },
        "oauth": {"providers": {}},
        "onboarding": False,
    }


@router.get("/api/version")
async def openwebui_get_version():
    """
    Avoid returning version/deployment_id so the UI does not force-reload on mismatch
    with the built-in APP_VERSION (see +layout.svelte getVersion handler).
    """
    return {}


@router.get("/api/changelog")
async def openwebui_get_changelog():
    return []


@router.get("/api/usage")
async def openwebui_usage(_: Annotated[str, Depends(require_auth)]):
    """Sidebar user menu (`getUsage`): `user_count`, optional `model_ids` for running models."""
    return {"user_count": 0, "model_ids": []}


@router.post("/api/v1/auths/signin")
async def openwebui_signin(body: SignInBody, settings: Annotated[Settings, Depends(get_settings)]):
    email = body.email.strip()
    exp_email = (settings.WEBUI_LOGIN_EMAIL or "").strip()
    exp_pw = settings.WEBUI_LOGIN_PASSWORD
    if exp_email and email != exp_email:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if exp_pw is not None and str(exp_pw) != "" and body.password != exp_pw:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = _issue_token(settings)
    return _session_user(settings, email, token)


@router.get("/api/v1/auths/")
async def openwebui_session_user(
    auth_token: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    bearer_out = auth_token
    if auth_token == "anonymous":
        bearer_out = _issue_token(settings)
    return _session_user(settings, "user@local", bearer_out)


@router.post("/api/v1/auths/add")
async def openwebui_auths_add(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
):
    """Admin Add User — no user DB; return a user-shaped object so the UI can refresh lists."""
    name = (body.get("name") or "").strip() or "User"
    email = (body.get("email") or "").strip() or "user@local"
    role = (body.get("role") or "user").strip() or "user"
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "email": email,
        "role": role,
        "profile_image_url": body.get("profile_image_url"),
    }


@router.post("/api/v1/auths/update/timezone")
async def openwebui_update_timezone(
    _: Annotated[str, Depends(require_auth)],
    _body: TimezoneBody,
):
    return {"ok": True}


@router.get("/api/v1/users/user/settings")
async def openwebui_user_settings(_: Annotated[str, Depends(require_auth)]):
    """Minimal shape: layout expects `ui` for theme / interface prefs."""
    return {"ui": {}}


@router.post("/api/v1/users/user/settings/update")
async def openwebui_user_settings_update(
    _: Annotated[str, Depends(require_auth)],
    _body: Annotated[Dict[str, Any], Body()],
):
    """No-op: compat backend has no user-settings DB; UI keeps prefs in localStorage."""
    return {"ok": True}


@router.get("/api/v1/tools/")
async def openwebui_tools_list(_: Annotated[str, Depends(require_auth)]):
    """Open WebUI `getTools` — JSON array of tool records."""
    return _tools_list_payload()


@router.get("/api/v1/tools/list")
async def openwebui_tools_list_workspace(_: Annotated[str, Depends(require_auth)]):
    """Workspace Tools (`getToolList`): JSON array of tool records."""
    return _tools_list_payload()


@router.post("/api/v1/tools/create")
async def openwebui_tools_create(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    tid = body.get("id")
    if not isinstance(tid, str) or not tid.strip():
        tid = str(uuid.uuid4())
    else:
        tid = tid.strip()
    ag = body.get("access_grants")
    if not isinstance(ag, list):
        ag = []
    rec: Dict[str, Any] = {
        "id": tid,
        "name": str(body.get("name") or tid)[:512],
        "meta": body.get("meta") if isinstance(body.get("meta"), dict) else {},
        "content": str(body.get("content") or ""),
        "access_grants": ag,
        "write_access": True,
        "user_id": str(body.get("user_id") or ""),
        "user": body.get("user") if isinstance(body.get("user"), dict) else None,
    }
    _TOOLS_STORE[tid] = rec
    return _tool_response(rec)


@router.get("/api/v1/tools/export")
async def openwebui_tools_export(_: Annotated[str, Depends(require_auth)]):
    return _tools_list_payload()


@router.post("/api/v1/tools/load/url")
async def openwebui_tools_load_url(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    url = str(body.get("url") or "").strip()
    name = Path(urlparse(url).path).name or "imported-tool"
    if not name.endswith(".py"):
        name = f"{name}.py"
    return {
        "id": str(uuid.uuid4()),
        "name": name[:256],
        "meta": {"description": f"Stub import from {url[:200]}"},
        "content": (
            "import os\nfrom pydantic import BaseModel, Field\n\n"
            "class Tools:\n"
            "    def __init__(self):\n"
            "        pass\n\n"
            "    def example(self) -> str:\n"
            "        \"\"\"Replace this stub with code from the source URL.\"\"\"\n"
            "        return 'ok'\n"
        ),
        "access_grants": [],
    }


@router.get("/api/v1/tools/id/{tool_id}")
async def openwebui_tools_get_by_id(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    rec = _TOOLS_STORE.get(tool_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    return _tool_response(rec)


@router.post("/api/v1/tools/id/{tool_id}/update")
async def openwebui_tools_update(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    rec = _TOOLS_STORE.get(tool_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    if isinstance(body.get("name"), str):
        rec["name"] = body["name"][:512]
    if isinstance(body.get("meta"), dict):
        rec["meta"] = body["meta"]
    if isinstance(body.get("content"), str):
        rec["content"] = body["content"]
    if isinstance(body.get("access_grants"), list):
        rec["access_grants"] = body["access_grants"]
    if "write_access" in body:
        rec["write_access"] = bool(body["write_access"])
    return _tool_response(rec)


@router.post("/api/v1/tools/id/{tool_id}/access/update")
async def openwebui_tools_access_update(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    rec = _TOOLS_STORE.get(tool_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    ag = body.get("access_grants")
    if isinstance(ag, list):
        rec["access_grants"] = ag
    return _tool_response(rec)


@router.delete("/api/v1/tools/id/{tool_id}/delete")
async def openwebui_tools_delete(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    _TOOLS_STORE.pop(tool_id, None)
    _TOOLS_VALVES.pop(tool_id, None)
    _TOOLS_USER_VALVES.pop(tool_id, None)
    return True


@router.get("/api/v1/tools/id/{tool_id}/valves")
async def openwebui_tools_valves_get(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return _TOOLS_VALVES.get(tool_id, {})


@router.get("/api/v1/tools/id/{tool_id}/valves/spec")
async def openwebui_tools_valves_spec(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"type": "object", "properties": {}}


@router.post("/api/v1/tools/id/{tool_id}/valves/update")
async def openwebui_tools_valves_update(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    prev = _TOOLS_VALVES.get(tool_id, {})
    if isinstance(body, dict):
        prev.update(body)
    _TOOLS_VALVES[tool_id] = prev
    return prev


@router.get("/api/v1/tools/id/{tool_id}/valves/user")
async def openwebui_tools_user_valves_get(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return _TOOLS_USER_VALVES.get(tool_id, {})


@router.get("/api/v1/tools/id/{tool_id}/valves/user/spec")
async def openwebui_tools_user_valves_spec(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"type": "object", "properties": {}}


@router.post("/api/v1/tools/id/{tool_id}/valves/user/update")
async def openwebui_tools_user_valves_update(
    _: Annotated[str, Depends(require_auth)],
    tool_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    if tool_id not in _TOOLS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    prev = _TOOLS_USER_VALVES.get(tool_id, {})
    if isinstance(body, dict):
        prev.update(body)
    _TOOLS_USER_VALVES[tool_id] = prev
    return prev


@router.get("/api/v1/prompts/list")
async def openwebui_prompts_list(
    _: Annotated[str, Depends(require_auth)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    tag: Optional[str] = Query(None),
    order_by: Optional[str] = Query(None, alias="order_by"),
    direction: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    """Workspace Prompts (`getPromptItems`)."""
    _ = (query, view_option, tag, order_by, direction, page)
    return {"items": [], "total": 0}


@router.get("/api/v1/prompts/tags")
async def openwebui_prompts_tags(_: Annotated[str, Depends(require_auth)]):
    """Prompt tag filter chips."""
    return []


@router.post("/api/v1/functions/create")
async def openwebui_functions_create(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    fid = body.get("id")
    if not isinstance(fid, str) or not fid.strip():
        fid = str(uuid.uuid4())
    else:
        fid = fid.strip()
    rec: Dict[str, Any] = {
        "id": fid,
        "name": str(body.get("name") or fid)[:512],
        "meta": body.get("meta") if isinstance(body.get("meta"), dict) else {},
        "content": str(body.get("content") or ""),
        "is_active": True,
        "is_global": False,
    }
    _FUNCTIONS_STORE[fid] = rec
    return _function_response(rec)


@router.get("/api/v1/functions/export")
async def openwebui_functions_export(_: Annotated[str, Depends(require_auth)]):
    return _functions_list_payload()


@router.post("/api/v1/functions/load/url")
async def openwebui_functions_load_url(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body(...)],
):
    url = str(body.get("url") or "").strip()
    name = Path(urlparse(url).path).name or "imported-function"
    if not name.endswith(".py"):
        name = f"{name}.py"
    return {
        "id": str(uuid.uuid4()),
        "name": name[:256],
        "meta": {"description": f"Stub import from {url[:200]}"},
        "content": (
            '"""\ntitle: Imported function (stub)\n"""\n\n'
            "def main():\n"
            "    return {'result': 'Replace this stub with code from the source URL.'}\n"
        ),
    }


@router.get("/api/v1/functions/id/{function_id}")
async def openwebui_functions_get_by_id(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    rec = _FUNCTIONS_STORE.get(function_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    return _function_response(rec)


@router.post("/api/v1/functions/id/{function_id}/update")
async def openwebui_functions_update(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    rec = _FUNCTIONS_STORE.get(function_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    if isinstance(body.get("name"), str):
        rec["name"] = body["name"][:512]
    if isinstance(body.get("meta"), dict):
        rec["meta"] = body["meta"]
    if isinstance(body.get("content"), str):
        rec["content"] = body["content"]
    if "is_active" in body:
        rec["is_active"] = bool(body["is_active"])
    if "is_global" in body:
        rec["is_global"] = bool(body["is_global"])
    return _function_response(rec)


@router.delete("/api/v1/functions/id/{function_id}/delete")
async def openwebui_functions_delete(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    _FUNCTIONS_STORE.pop(function_id, None)
    _FUNCTIONS_VALVES.pop(function_id, None)
    _FUNCTIONS_USER_VALVES.pop(function_id, None)
    return True


@router.post("/api/v1/functions/id/{function_id}/toggle")
async def openwebui_functions_toggle(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    rec = _FUNCTIONS_STORE.get(function_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    rec["is_active"] = not bool(rec.get("is_active", True))
    return _function_response(rec)


@router.post("/api/v1/functions/id/{function_id}/toggle/global")
async def openwebui_functions_toggle_global(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    rec = _FUNCTIONS_STORE.get(function_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Not Found")
    rec["is_global"] = not bool(rec.get("is_global", False))
    return _function_response(rec)


@router.get("/api/v1/functions/id/{function_id}/valves")
async def openwebui_functions_valves_get(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return _FUNCTIONS_VALVES.get(function_id, {})


@router.get("/api/v1/functions/id/{function_id}/valves/spec")
async def openwebui_functions_valves_spec(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"type": "object", "properties": {}}


@router.post("/api/v1/functions/id/{function_id}/valves/update")
async def openwebui_functions_valves_update(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    prev = _FUNCTIONS_VALVES.get(function_id, {})
    if isinstance(body, dict):
        prev.update(body)
    _FUNCTIONS_VALVES[function_id] = prev
    return prev


@router.get("/api/v1/functions/id/{function_id}/valves/user")
async def openwebui_functions_user_valves_get(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return _FUNCTIONS_USER_VALVES.get(function_id, {})


@router.get("/api/v1/functions/id/{function_id}/valves/user/spec")
async def openwebui_functions_user_valves_spec(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"type": "object", "properties": {}}


@router.post("/api/v1/functions/id/{function_id}/valves/user/update")
async def openwebui_functions_user_valves_update(
    _: Annotated[str, Depends(require_auth)],
    function_id: str,
    body: Annotated[Dict[str, Any], Body(...)],
):
    if function_id not in _FUNCTIONS_STORE:
        raise HTTPException(status_code=404, detail="Not Found")
    prev = _FUNCTIONS_USER_VALVES.get(function_id, {})
    if isinstance(body, dict):
        prev.update(body)
    _FUNCTIONS_USER_VALVES[function_id] = prev
    return prev


@router.get("/api/v1/functions/")
async def openwebui_functions_list(_: Annotated[str, Depends(require_auth)]):
    return _functions_list_payload()


@router.get("/api/v1/folders/")
async def openwebui_folders_list(_: Annotated[str, Depends(require_auth)]):
    """Sidebar expects folder objects with id, name, parent_id, updated_at, etc."""
    return []


@router.get("/api/v1/groups/")
async def openwebui_groups_list(
    _: Annotated[str, Depends(require_auth)],
    share: Optional[bool] = Query(None),
):
    """Workspace model groups (`getGroups`); each item should have `id` when non-empty."""
    return []


@router.get("/api/v1/users/")
async def openwebui_users_list(
    _: Annotated[str, Depends(require_auth)],
    page: int = Query(1, ge=1),
    query: Optional[str] = Query(None),
    order_by: str = Query("created_at"),
    direction: str = Query("asc"),
):
    """Admin user table (`getUsers`): expects `users` and `total`."""
    return {"users": [], "total": 0}


@router.get("/api/v1/chats/all/tags")
async def openwebui_chats_all_tags(_: Annotated[str, Depends(require_auth)]):
    """Each tag should have at least `id` and `name` when non-empty."""
    return []


@router.get("/api/v1/configs/banners")
async def openwebui_configs_banners(_: Annotated[str, Depends(require_auth)]):
    return []


@router.get("/api/v1/terminals/")
async def openwebui_terminals_list(_: Annotated[str, Depends(require_auth)]):
    return []


# --- Admin & workspace settings (empty / safe defaults; not persisted) ---


@router.get("/api/v1/evaluations/leaderboard")
async def openwebui_evaluations_leaderboard(
    _: Annotated[str, Depends(require_auth)],
    query: Optional[str] = Query(None),
):
    return {"entries": []}


@router.get("/api/v1/evaluations/config")
async def openwebui_evaluations_config(_: Annotated[str, Depends(require_auth)]):
    return dict(_EVALUATIONS_CONFIG_STUB)


@router.post("/api/v1/evaluations/config")
async def openwebui_evaluations_config_update(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
):
    return body


@router.get("/api/v1/evaluations/feedbacks/models")
async def openwebui_evaluations_feedback_models(_: Annotated[str, Depends(require_auth)]):
    """`getFeedbackModelIds` expects a JSON array of model id strings."""
    return []


@router.get("/api/v1/evaluations/feedbacks/list")
async def openwebui_evaluations_feedback_list(
    _: Annotated[str, Depends(require_auth)],
    order_by: str = Query("updated_at"),
    direction: str = Query("desc"),
    page: int = Query(1, ge=1),
    model_id: Optional[str] = Query(None),
):
    """Admin Feedbacks table (`getFeedbackItems`): `{ items, total }`."""
    del order_by, direction, page, model_id
    return {"items": [], "total": 0}


@router.post("/api/v1/evaluations/feedback")
async def openwebui_evaluations_feedback_create(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
):
    """Persist message rating metadata for the UI (`createNewFeedback` expects `id`)."""
    fid = str(uuid.uuid4())
    rec = {**body, "id": fid}
    _EVAL_FEEDBACK_STORE[fid] = rec
    return rec


@router.get("/api/v1/evaluations/feedback/{feedback_id}")
async def openwebui_evaluations_feedback_get(
    _: Annotated[str, Depends(require_auth)],
    feedback_id: str,
):
    rec = _EVAL_FEEDBACK_STORE.get(feedback_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    return rec


@router.post("/api/v1/evaluations/feedback/{feedback_id}")
async def openwebui_evaluations_feedback_update(
    _: Annotated[str, Depends(require_auth)],
    feedback_id: str,
    body: Annotated[Dict[str, Any], Body()],
):
    prev = _EVAL_FEEDBACK_STORE.get(feedback_id, {})
    rec = {**prev, **body, "id": feedback_id}
    _EVAL_FEEDBACK_STORE[feedback_id] = rec
    return rec


@router.delete("/api/v1/evaluations/feedback/{feedback_id}")
async def openwebui_evaluations_feedback_delete(
    _: Annotated[str, Depends(require_auth)],
    feedback_id: str,
):
    _EVAL_FEEDBACK_STORE.pop(feedback_id, None)
    return True


@router.post("/api/v1/tasks/active/chats")
async def openwebui_tasks_active_chats(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
):
    """Sidebar `checkActiveChats`: which chat ids still have background tasks."""
    _ = body
    return {"active_chat_ids": []}


@router.get("/api/v1/functions/list")
async def openwebui_functions_list_alias(_: Annotated[str, Depends(require_auth)]):
    return _functions_list_payload()


@router.get("/api/v1/auths/admin/config")
async def openwebui_admin_config_get(_: Annotated[str, Depends(require_auth)]):
    return {}


@router.post("/api/v1/auths/admin/config")
async def openwebui_admin_config_post(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
):
    return body


@router.get("/api/v1/auths/admin/config/ldap")
async def openwebui_ldap_config_get(_: Annotated[str, Depends(require_auth)]):
    return {"ENABLE_LDAP": False}


@router.get("/api/v1/auths/admin/config/ldap/server")
async def openwebui_ldap_server_get(_: Annotated[str, Depends(require_auth)]):
    return dict(_LDAP_SERVER_STUB)


@router.get("/api/webhook")
async def openwebui_webhook_get(_: Annotated[str, Depends(require_auth)]):
    return {"url": ""}


@router.get("/ollama/config")
async def openwebui_ollama_config(_: Annotated[str, Depends(require_auth)]):
    return {
        "ENABLE_OLLAMA_API": False,
        "OLLAMA_BASE_URLS": [],
        "OLLAMA_API_CONFIGS": {},
    }


@router.get("/ollama/api/version/{url_idx}")
async def ollama_api_version_indexed(
    _: Annotated[str, Depends(require_auth)],
    url_idx: int,
):
    """Per-connection index from `getOllamaVersion(token, urlIdx)` — same body as Ollama `/api/version`."""
    del url_idx
    return {"version": "0.0.0-compat"}


@router.get("/ollama/api/version")
async def ollama_api_version(_: Annotated[str, Depends(require_auth)]):
    """Ollama-compatible JSON for `getOllamaVersion` (`OLLAMA_API_BASE_URL` + `/api/version`)."""
    return {"version": "0.0.0-compat"}


@router.get("/openai/config")
async def openwebui_openai_config(_: Annotated[str, Depends(require_auth)]):
    return {
        "ENABLE_OPENAI_API": False,
        "OPENAI_API_BASE_URLS": [],
        "OPENAI_API_KEYS": [],
        "OPENAI_API_CONFIGS": {},
    }


@router.get("/api/v1/configs/connections")
async def openwebui_configs_connections(_: Annotated[str, Depends(require_auth)]):
    return {}


@router.get("/api/v1/configs/models")
async def openwebui_configs_models(_: Annotated[str, Depends(require_auth)]):
    return dict(_MODELS_CONFIG_STUB)


@router.get("/api/v1/configs/models/defaults")
async def openwebui_configs_models_defaults(_: Annotated[str, Depends(require_auth)]):
    """`getModelsDefaults` / ModelEditor: `DEFAULT_MODEL_METADATA` with optional nested defaults."""
    return {"DEFAULT_MODEL_METADATA": _MODELS_CONFIG_STUB.get("DEFAULT_MODEL_METADATA") or {}}


@router.get("/api/v1/skills/list")
async def openwebui_skills_list(
    _: Annotated[str, Depends(require_auth)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    page: Optional[int] = Query(None),
):
    """`getSkillItems` expects `{ items: [...] }`."""
    return {"items": []}


@router.get("/api/v1/notes/search")
async def openwebui_notes_search(
    _: Annotated[str, Depends(require_auth)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    permission: Optional[str] = Query(None),
    order_by: Optional[str] = Query(None, alias="order_by"),
    page: Optional[int] = Query(None),
):
    return {"items": [], "total": 0}


@router.get("/api/v1/models/list")
async def openwebui_models_list(
    _: Annotated[str, Depends(require_auth)],
    query: Optional[str] = Query(None),
    view_option: Optional[str] = Query(None, alias="view_option"),
    tag: Optional[str] = Query(None),
    order_by: Optional[str] = Query(None, alias="order_by"),
    direction: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    """Workspace Models (`getModelItems`); empty list until presets are persisted."""
    _ = (query, view_option, tag, order_by, direction, page)
    return {"items": [], "total": 0}


@router.get("/api/v1/models/tags")
async def openwebui_models_tags(_: Annotated[str, Depends(require_auth)]):
    """Tag filter chips for workspace models."""
    return []


@router.post("/api/v1/models/model/update")
async def openwebui_models_model_update(
    _: Annotated[str, Depends(require_auth)],
    body: Annotated[Dict[str, Any], Body()],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Workspace model save; echo payload so the UI treats the request as successful (no DB)."""
    mid = body.get("id") or settings.QWEN_MODEL
    name = body.get("name") or mid
    return {
        "id": mid,
        "object": "model",
        "name": name,
        "base_model_id": body.get("base_model_id"),
        "meta": body.get("meta") if isinstance(body.get("meta"), dict) else {},
        "params": body.get("params") if isinstance(body.get("params"), dict) else {},
        "access_grants": body.get("access_grants") if isinstance(body.get("access_grants"), list) else [],
        "is_active": body.get("is_active", True),
        "write_access": True,
        "user": {
            "id": "compat-user",
            "name": "User",
            "email": "user@local",
        },
    }


@router.get("/api/v1/models/base")
async def openwebui_api_v1_models_base(
    _: Annotated[str, Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Workspace/admin expect a JSON array (not `{data: [...]}`)."""
    mid = settings.QWEN_MODEL
    return [
        {
            "id": mid,
            "name": mid,
            "object": "model",
            "owned_by": "qwen",
            "openai": {"id": mid},
            "is_active": True,
        }
    ]


@router.get("/api/v1/configs/tool_servers")
async def openwebui_configs_tool_servers(_: Annotated[str, Depends(require_auth)]):
    return {"TOOL_SERVER_CONNECTIONS": []}


@router.get("/api/v1/configs/terminal_servers")
async def openwebui_configs_terminal_servers(_: Annotated[str, Depends(require_auth)]):
    return {"TERMINAL_SERVER_CONNECTIONS": []}


@router.get("/api/v1/retrieval/embedding")
async def openwebui_retrieval_embedding(_: Annotated[str, Depends(require_auth)]):
    return dict(_EMBEDDING_CONFIG_STUB)


@router.get("/api/v1/retrieval/config")
async def openwebui_retrieval_config(_: Annotated[str, Depends(require_auth)]):
    return dict(_RAG_CONFIG_STUB)


@router.post("/api/v1/retrieval/process/web")
async def openwebui_retrieval_process_web(
    _: Annotated[str, Depends(require_auth)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    body: Annotated[Dict[str, Any], Body()],
    process: bool = Query(True),
):
    """
    Fetch a public URL, extract text like a normal upload, and return a `file` object
    so chat can attach `files[].file.id` for RAG context.
    """
    _ = process
    url_str = (body.get("url") or "").strip()
    if not url_str:
        raise HTTPException(status_code=400, detail="url required")
    parsed = urlparse(url_str)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid URL")

    path_last = Path(parsed.path).name
    if path_last and "." in path_last:
        display_name = "".join(c for c in path_last if c.isalnum() or c in "._- ")[:200] or "page.html"
    else:
        display_name = "page.html"

    collection_name = body.get("collection_name") if isinstance(body.get("collection_name"), str) else ""
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    timeout = httpx.Timeout(45.0, connect=15.0)
    headers = {"User-Agent": "OpenWebUI-Compat/1.0"}
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url_str)
            resp.raise_for_status()
            data = resp.content
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"URL returned {e.response.status_code}") from e
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch URL: {e}") from e

    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Page exceeds max {settings.MAX_UPLOAD_MB} MB")

    ct = resp.headers.get("content-type", "").split(";")[0].strip() or "text/html"

    fs = FileService(settings)
    file_id, dest_path = fs.save_upload(display_name, data, ct)
    text, parse_err = parse_document(display_name, data, settings.MAX_PARSED_CHARS_PER_FILE)
    cleaned = clean_text(text) if text and not parse_err else (text or "")
    rec = FileRecord(
        id=file_id,
        filename=display_name,
        path=str(dest_path),
        content_type=ct,
        size_bytes=len(data),
        parsed_content=cleaned if not parse_err else None,
        parse_error=parse_err,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    return {
        "collection_name": collection_name or "",
        "file": {
            "id": rec.id,
            "filename": rec.filename,
            "name": rec.filename,
            "type": "file",
            "content_type": rec.content_type,
            "size": rec.size_bytes,
            "meta": {
                "name": rec.filename,
                "collection_name": collection_name or "",
            },
        },
    }


@router.get("/api/v1/configs/code_execution")
async def openwebui_configs_code_execution(_: Annotated[str, Depends(require_auth)]):
    return dict(_CODE_EXEC_STUB)


@router.get("/api/v1/tasks/config")
async def openwebui_tasks_config(_: Annotated[str, Depends(require_auth)]):
    return dict(_TASK_CONFIG_STUB)


@router.get("/api/v1/audio/config")
async def openwebui_audio_config(_: Annotated[str, Depends(require_auth)]):
    return dict(_AUDIO_CONFIG_STUB)


@router.get("/api/v1/images/config")
async def openwebui_images_admin_config(_: Annotated[str, Depends(require_auth)]):
    return dict(_IMAGES_ADMIN_CONFIG_STUB)


class ImageGenerationsBody(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=16_000)


@router.get("/api/v1/images/models")
async def openwebui_images_models(_: Annotated[str, Depends(require_auth)]):
    return [
        {"id": "wanx-v1", "name": "DashScope wanx-v1 (text-to-image)"},
        {"id": "wanx2.1-imageedit", "name": "DashScope wanx2.1-imageedit (image edit)"},
    ]


@router.post("/api/v1/images/generations")
async def openwebui_images_generations(
    _: Annotated[str, Depends(require_auth)],
    body: ImageGenerationsBody,
):
    from app.services import image_gen_service

    try:
        return await image_gen_service.text_to_image(body.prompt)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.post("/api/v1/images/edit")
async def openwebui_images_edit(
    _: Annotated[str, Depends(require_auth)],
    body: Dict[str, Any] = Body(...),
):
    from app.services import image_gen_service

    fd = body.get("form_data") if isinstance(body.get("form_data"), dict) else {}
    prompt = str(fd.get("prompt") or "")
    image = fd.get("image")
    model = fd.get("model")
    if isinstance(model, str) and not model.strip():
        model = None
    elif model is not None and not isinstance(model, str):
        model = str(model)
    try:
        return await image_gen_service.image_edit(prompt, image, model=model)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/api/v1/pipelines/list")
async def openwebui_pipelines_list(_: Annotated[str, Depends(require_auth)]):
    return {"data": []}


@router.get("/api/v1/models/model/profile/image")
async def openwebui_model_profile_image(
    model_id: Annotated[str, Query(alias="id")],
    lang: str = Query(""),
    voice: bool = Query(False),
):
    """Open WebUI loads model icons from this URL; `lang` / `voice` are ignored."""
    return Response(content=_default_model_profile_png(), media_type="image/png")


@router.get("/api/v1/users/{user_id}/profile/image")
async def openwebui_user_profile_image(user_id: str):
    """User avatar URL used in sidebar / messages; unauthenticated for `<img>`."""
    return Response(content=_svg_rounded_avatar(user_id), media_type="image/svg+xml")


@router.get("/static/default_model_avatar.png")
async def openwebui_static_default_model_avatar():
    """Default model image for workspace editor when no custom URL is set."""
    return Response(content=_default_model_profile_png(), media_type="image/png")


@router.get("/static/favicon.png")
@router.get("/static/favicon-dark.png")
async def openwebui_static_favicon_png():
    return Response(content=_TINY_PNG, media_type="image/png")
