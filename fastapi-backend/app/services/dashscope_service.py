"""
Alibaba Cloud DashScope integration:

- **dashscope_compatible** (default when `DASHSCOPE_API_KEY` set): HTTP OpenAI-compatible
  `POST {base}/chat/completions` (see Alibaba docs).
- **dashscope_native**: official `dashscope` SDK `Generation.call` (sync; streaming not supported here — use compatible).
- **openai_compatible**: generic gateway (`QWEN_BASE_URL` + `QWEN_API_KEY`).

Features: retries, RPM/TPM limiter, token estimate, tools passthrough, SSE streaming.
"""

from __future__ import annotations

import asyncio
import json
import random
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import httpx

from app.config import Settings, get_settings
from app.services.dashscope_messages import (
    openai_messages_to_compatible,
    openai_messages_to_dashscope_native,
)
from app.services.token_utils import estimate_messages_tokens, extract_usage_from_response
from app.utils.logger import get_logger
from app.utils.rate_limit import AsyncSlidingWindowLimiter

log = get_logger(__name__)

_limiter: Optional[AsyncSlidingWindowLimiter] = None


def _get_limiter(settings: Settings) -> AsyncSlidingWindowLimiter:
    global _limiter
    if _limiter is None:
        _limiter = AsyncSlidingWindowLimiter(
            settings.RATE_LIMIT_RPM,
            settings.RATE_LIMIT_TPM,
        )
    return _limiter


class DashScopeError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None, body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def _resolve_provider(settings: Settings) -> str:
    if settings.LLM_PROVIDER != "auto":
        return settings.LLM_PROVIDER
    if settings.DASHSCOPE_API_KEY.strip():
        return "dashscope_compatible"
    return "openai_compatible"


def _resolve_endpoint_key(settings: Settings) -> Tuple[str, str]:
    mode = _resolve_provider(settings)
    if mode == "openai_compatible":
        base = settings.QWEN_BASE_URL.rstrip("/")
        key = settings.QWEN_API_KEY.strip()
    else:
        base = settings.DASHSCOPE_BASE_URL.rstrip("/")
        key = settings.DASHSCOPE_API_KEY.strip() or settings.QWEN_API_KEY.strip()
    return base, key


def _build_payload(
    messages: List[Dict[str, Any]],
    model: str,
    stream: bool,
    extra: Dict[str, Any],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "model": model,
        "messages": openai_messages_to_compatible(messages),
        "stream": stream,
    }
    for k, v in extra.items():
        if v is not None and k not in ("stream", "model", "messages"):
            payload[k] = v
    return payload


def _headers(api_key: str) -> Dict[str, str]:
    h = {"Content-Type": "application/json"}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


async def _sleep_backoff(attempt: int, base: float, max_wait: float) -> None:
    wait = min(max_wait, base * (2**attempt) + random.uniform(0, 0.25))
    await asyncio.sleep(wait)


async def _post_json_with_retries(
    settings: Settings,
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
) -> httpx.Response:
    limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
    timeout = httpx.Timeout(settings.LLM_HTTP_TIMEOUT)
    max_att = max(1, settings.LLM_MAX_RETRIES)
    last_exc: Optional[Exception] = None
    retry_codes = set(settings.LLM_RETRY_STATUS_CODES)

    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        for attempt in range(max_att):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code in retry_codes and attempt < max_att - 1:
                    await resp.aread()
                    await _sleep_backoff(attempt, settings.LLM_RETRY_BASE_DELAY, settings.LLM_RETRY_MAX_DELAY)
                    continue
                resp.raise_for_status()
                return resp
            except httpx.HTTPStatusError as e:
                last_exc = e
                code = e.response.status_code if e.response is not None else 0
                if code in retry_codes and attempt < max_att - 1:
                    try:
                        await e.response.aread()
                    except Exception:
                        pass
                    await _sleep_backoff(attempt, settings.LLM_RETRY_BASE_DELAY, settings.LLM_RETRY_MAX_DELAY)
                    continue
                raise DashScopeError(str(e), status_code=code, body=e.response.text if e.response else None) from e
            except httpx.RequestError as e:
                last_exc = e
                if attempt < max_att - 1:
                    await _sleep_backoff(attempt, settings.LLM_RETRY_BASE_DELAY, settings.LLM_RETRY_MAX_DELAY)
                    continue
                raise DashScopeError(f"HTTP request failed: {e}") from e

    raise DashScopeError(str(last_exc or "retry exhausted"))


def _native_sync_completion(
    settings: Settings,
    messages: List[Dict[str, Any]],
    model: str,
    extra: Dict[str, Any],
) -> Dict[str, Any]:
    import dashscope
    from dashscope import Generation

    dashscope.api_key = settings.DASHSCOPE_API_KEY.strip() or settings.QWEN_API_KEY.strip()
    native_msgs = openai_messages_to_dashscope_native(messages)
    kw = {
        "temperature": extra.get("temperature"),
        "top_p": extra.get("top_p"),
        "max_tokens": extra.get("max_tokens"),
        "stop": extra.get("stop"),
        "result_format": "message",
    }
    kw = {k: v for k, v in kw.items() if v is not None}
    resp = Generation.call(model=model, messages=native_msgs, **kw)
    status = getattr(resp, "status_code", None) or getattr(resp, "code", None)
    if status and int(status) != 200:
        msg = getattr(resp, "message", None) or str(resp)
        raise DashScopeError(msg, status_code=int(status))

    output = getattr(resp, "output", None)
    text = ""
    if isinstance(output, dict):
        ch = output.get("choices") or []
        if ch:
            msg = ch[0].get("message") or {}
            text = msg.get("content") or ""
        if not text:
            text = output.get("text") or ""
    elif output is not None:
        text = str(output)

    req_id = getattr(resp, "request_id", None) or "dashscope"
    usage = getattr(resp, "usage", None)
    usage_dict: Dict[str, Any] = {}
    if isinstance(usage, dict):
        usage_dict = {
            "prompt_tokens": usage.get("input_tokens") or usage.get("prompt_tokens"),
            "completion_tokens": usage.get("output_tokens") or usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        }
    return {
        "id": str(req_id),
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {k: v for k, v in usage_dict.items() if v is not None},
    }


class DashScopeClient:
    """High-level client used by `QwenService`."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    @property
    def provider(self) -> str:
        return _resolve_provider(self.settings)

    async def chat_completions(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        mid = model or self.settings.QWEN_MODEL
        est = estimate_messages_tokens(messages) + int(extra.get("max_tokens") or 4096)
        await _get_limiter(self.settings).acquire(estimated_tokens=min(est, self.settings.RATE_LIMIT_TPM))

        if self.provider == "dashscope_native":
            data = await asyncio.to_thread(_native_sync_completion, self.settings, messages, mid, extra)
            pt, ct, tt = extract_usage_from_response(data)
            if tt > 0:
                await _get_limiter(self.settings).record_actual_tokens(tt)
            return data

        base, key = _resolve_endpoint_key(self.settings)
        if not key and "aliyuncs.com" in base:
            raise DashScopeError("DASHSCOPE_API_KEY (or QWEN_API_KEY) is required for DashScope")

        url = f"{base}/chat/completions"
        payload = _build_payload(messages, mid, False, extra)
        log.debug("LLM POST %s model=%s extra_keys=%s", url, mid, list(extra.keys()))

        resp = await _post_json_with_retries(self.settings, url, _headers(key), payload)
        data = resp.json()
        pt, ct, tt = extract_usage_from_response(data)
        if tt > 0:
            await _get_limiter(self.settings).record_actual_tokens(tt)
        return data

    async def chat_completions_stream(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        **extra: Any,
    ) -> AsyncIterator[str]:
        if self.provider == "dashscope_native":
            raise DashScopeError(
                "Streaming is not implemented for dashscope_native; set LLM_PROVIDER=dashscope_compatible"
            )

        mid = model or self.settings.QWEN_MODEL
        est = estimate_messages_tokens(messages) + int(extra.get("max_tokens") or 4096)
        await _get_limiter(self.settings).acquire(estimated_tokens=min(est, self.settings.RATE_LIMIT_TPM))

        base, key = _resolve_endpoint_key(self.settings)
        url = f"{base}/chat/completions"
        payload = _build_payload(messages, mid, True, extra)
        retry_codes = set(self.settings.LLM_RETRY_STATUS_CODES)
        max_att = max(1, self.settings.LLM_MAX_RETRIES)
        limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
        timeout = httpx.Timeout(self.settings.LLM_HTTP_TIMEOUT)

        last_err: Optional[Exception] = None
        for attempt in range(max_att):
            try:
                async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
                    async with client.stream("POST", url, json=payload, headers=_headers(key)) as response:
                        if response.status_code in retry_codes and attempt < max_att - 1:
                            await response.aread()
                            await _sleep_backoff(
                                attempt, self.settings.LLM_RETRY_BASE_DELAY, self.settings.LLM_RETRY_MAX_DELAY
                            )
                            continue
                        response.raise_for_status()
                        buf_tokens = 0
                        async for line in response.aiter_lines():
                            if line:
                                yield line + "\n"
                                if line.startswith("data:") and "[DONE]" not in line:
                                    try:
                                        j = json.loads(line[5:].strip())
                                        u = j.get("usage")
                                        if isinstance(u, dict) and u.get("total_tokens"):
                                            buf_tokens = int(u["total_tokens"])
                                    except json.JSONDecodeError:
                                        pass
                        if buf_tokens:
                            await _get_limiter(self.settings).record_actual_tokens(buf_tokens)
                return
            except (httpx.HTTPStatusError, httpx.RequestError) as e:
                last_err = e
                if attempt < max_att - 1:
                    await _sleep_backoff(
                        attempt, self.settings.LLM_RETRY_BASE_DELAY, self.settings.LLM_RETRY_MAX_DELAY
                    )
                    continue
                raise DashScopeError(str(e)) from e

        raise DashScopeError(str(last_err or "stream failed"))
