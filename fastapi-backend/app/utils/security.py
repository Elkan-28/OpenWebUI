from typing import Annotated, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings

security_scheme = HTTPBearer(auto_error=False)


async def optional_bearer_token(
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Optional[str]:
    """Return raw token string if client sent Authorization: Bearer."""
    if credentials is None:
        return None
    return credentials.credentials


async def require_auth(
    token: Annotated[Optional[str], Depends(optional_bearer_token)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    """
    If API_BEARER_TOKEN is set in env, require matching Bearer token.
    If unset, allow any request (development only).
    """
    expected = settings.API_BEARER_TOKEN.strip()
    if not expected:
        return token or "anonymous"
    if token != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing bearer token",
        )
    return token
