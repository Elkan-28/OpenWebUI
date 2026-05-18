"""Open WebUI–compatible image generation via Alibaba DashScope (wanx)."""

from __future__ import annotations

import asyncio
import base64
import os
import re
import tempfile
from http import HTTPStatus
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from app.config import get_settings
from app.utils.logger import get_logger

log = get_logger(__name__)


def _api_key() -> str:
    s = get_settings()
    return (s.DASHSCOPE_API_KEY or s.QWEN_API_KEY or "").strip()


def _data_url_to_temp_path(data_url: str) -> str:
    m = re.match(r"^data:image/([\w+.-]+);base64,(.+)$", data_url, re.DOTALL)
    if not m:
        raise ValueError("expected data:image/...;base64,...")
    raw = base64.b64decode(m.group(2))
    suf = (m.group(1) or "png").split("+")[0].lower()
    if suf not in ("png", "jpeg", "jpg", "webp", "gif"):
        suf = "png"
    fd, path = tempfile.mkstemp(suffix=f".{suf}")
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)
    return path


def _urls_from_synthesis_response(resp: Any, api_key: str) -> List[Dict[str, str]]:
    from dashscope import ImageSynthesis

    def collect(r: Any) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        if r is None or r.status_code != HTTPStatus.OK:
            return out
        output = getattr(r, "output", None)
        if not output:
            return out
        results = getattr(output, "results", None) or []
        for item in results:
            if isinstance(item, dict):
                u = item.get("url")
            else:
                u = getattr(item, "url", None)
            if u:
                out.append({"url": u})
        return out

    urls = collect(resp)
    if urls:
        return urls
    output = getattr(resp, "output", None) if resp else None
    task_id = getattr(output, "task_id", None) if output else None
    if task_id:
        waited = ImageSynthesis.wait(resp, api_key=api_key)
        return collect(waited)
    return []


def _raise_if_business_error(resp: Any) -> None:
    if resp is None:
        raise RuntimeError("empty response from image API")
    if resp.status_code != HTTPStatus.OK:
        msg = getattr(resp, "message", None) or str(getattr(resp, "code", "")) or "image API error"
        raise RuntimeError(msg)
    output = getattr(resp, "output", None)
    ts = getattr(output, "task_status", None) if output else None
    if ts == "FAILED":
        msg = getattr(resp, "message", None) or "image synthesis failed"
        raise RuntimeError(msg)


def text_to_image_sync(prompt: str) -> List[Dict[str, str]]:
    from dashscope import ImageSynthesis

    api_key = _api_key()
    if not api_key:
        raise RuntimeError("Configure DASHSCOPE_API_KEY or QWEN_API_KEY for image generation")

    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("prompt is required")

    resp = ImageSynthesis.call(
        model=ImageSynthesis.Models.wanx_v1,
        prompt=prompt,
        api_key=api_key,
        n=1,
    )
    _raise_if_business_error(resp)
    urls = _urls_from_synthesis_response(resp, api_key)
    if not urls:
        raise RuntimeError("no image URLs returned; check DashScope account and model access")
    return urls


def image_edit_sync(
    prompt: str,
    image: Union[str, List[str]],
    model: Optional[str] = None,
) -> List[Dict[str, str]]:
    from dashscope import ImageSynthesis

    api_key = _api_key()
    if not api_key:
        raise RuntimeError("Configure DASHSCOPE_API_KEY or QWEN_API_KEY for image editing")

    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("prompt is required")

    one = image[0] if isinstance(image, list) else image
    if not one or not isinstance(one, str):
        raise ValueError("image is required")

    tmp: Optional[str] = None
    try:
        if one.startswith("data:"):
            tmp = _data_url_to_temp_path(one)
            base_image_url = Path(tmp).resolve().as_uri()
        else:
            base_image_url = one

        mdl = model or ImageSynthesis.Models.wanx_2_1_imageedit
        resp = ImageSynthesis.call(
            model=mdl,
            prompt=prompt,
            base_image_url=base_image_url,
            api_key=api_key,
            n=1,
        )
        _raise_if_business_error(resp)
        urls = _urls_from_synthesis_response(resp, api_key)
        if not urls:
            raise RuntimeError("no image URLs returned from edit task")
        return urls
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                log.debug("temp image cleanup failed", exc_info=True)


async def text_to_image(prompt: str) -> List[Dict[str, str]]:
    return await asyncio.to_thread(text_to_image_sync, prompt)


async def image_edit(
    prompt: str,
    image: Union[str, List[str]],
    model: Optional[str] = None,
) -> List[Dict[str, str]]:
    return await asyncio.to_thread(image_edit_sync, prompt, image, model)
