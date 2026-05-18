"""
OpenAI Chat Completions message format ↔ DashScope expectations.

DashScope *compatible-mode* uses OpenAI-shaped payloads; this module normalizes edge cases
and maps to DashScope *native* Generation.call when needed.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional


def openai_messages_to_compatible(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Strip unknown keys; keep content/tool_calls/tool_call_id for OpenAI-compatible APIs."""
    out: List[Dict[str, Any]] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role not in ("system", "user", "assistant", "tool", "function"):
            continue
        entry: Dict[str, Any] = {"role": role}
        if "content" in m:
            entry["content"] = m["content"]
        if role == "assistant" and m.get("tool_calls"):
            entry["tool_calls"] = m["tool_calls"]
        if role == "tool" and m.get("tool_call_id"):
            entry["tool_call_id"] = m["tool_call_id"]
            if "name" in m:
                entry["name"] = m["name"]
        if role == "function" and m.get("name"):
            entry["name"] = m["name"]
        out.append(entry)
    return out


def openai_messages_to_dashscope_native(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    DashScope Generation `messages` (text-centric). Tool messages flattened to text if needed.
    """
    native: List[Dict[str, Any]] = []
    for m in openai_messages_to_compatible(messages):
        role = m["role"]
        content = m.get("content")
        if role == "tool":
            text = content if isinstance(content, str) else str(content)
            native.append(
                {
                    "role": "user",
                    "content": f"[tool result id={m.get('tool_call_id', '')}]\n{text}",
                }
            )
            continue
        if role == "assistant" and m.get("tool_calls"):
            parts = []
            if content:
                parts.append(str(content))
            for tc in m["tool_calls"]:
                fn = (tc or {}).get("function") or {}
                parts.append(f"[call {fn.get('name', '')}]\n{fn.get('arguments', '')}")
            native.append({"role": "assistant", "content": "\n".join(parts)})
            continue
        native.append({"role": role, "content": content})
    return native


def merge_openai_request_params(body_params: Dict[str, Any]) -> Dict[str, Any]:
    """Map nested Open WebUI `params` onto top-level OpenAI fields."""
    merged = dict(body_params)
    nested = merged.pop("params", None)
    if isinstance(nested, dict):
        for key in (
            "temperature",
            "top_p",
            "max_tokens",
            "presence_penalty",
            "frequency_penalty",
            "stop",
            "seed",
            "response_format",
        ):
            if key in nested and key not in merged:
                merged[key] = nested[key]
    return merged


OPENAI_TO_DASHSCOPE_EXTRA_KEYS = frozenset(
    {
        "temperature",
        "top_p",
        "max_tokens",
        "seed",
        "stop",
        "tools",
        "tool_choice",
        "response_format",
        "presence_penalty",
        "frequency_penalty",
        "n",
        "logit_bias",
        "user",
    }
)


def extract_llm_kwargs(body: Dict[str, Any]) -> Dict[str, Any]:
    """Pull provider kwargs from an Open WebUI / OpenAI-style request body."""
    merged = merge_openai_request_params(dict(body))
    return {k: merged[k] for k in OPENAI_TO_DASHSCOPE_EXTRA_KEYS if k in merged and merged[k] is not None}
