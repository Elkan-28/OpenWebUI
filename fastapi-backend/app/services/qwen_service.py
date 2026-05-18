from typing import Any, AsyncIterator, Dict, List, Optional

from app.config import Settings, get_settings
from app.services.dashscope_service import DashScopeClient


class QwenService:
    """
    LLM entrypoint for the app: DashScope (Alibaba) or generic OpenAI-compatible HTTP.

    See `DashScopeClient` for provider modes, retries, and rate limits.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._client = DashScopeClient(self.settings)

    async def chat_completions(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        return await self._client.chat_completions(messages, model=model, **extra)

    async def chat_completions_stream(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        **extra: Any,
    ) -> AsyncIterator[str]:
        async for chunk in self._client.chat_completions_stream(messages, model=model, **extra):
            yield chunk
