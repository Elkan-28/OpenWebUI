"""Run Python in an isolated subprocess with AST checks, timeouts, and optional Unix rlimits."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.config import Settings, get_settings
from app.utils.code_sandbox import UnsafeCodeError, validate_user_code
from app.utils.logger import get_logger

log = get_logger(__name__)

# fastapi-backend/ (project root containing `app/`)
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_CJK_FONT_URL = (
    "https://cdn.jsdelivr.net/gh/notofonts/noto-cjk@main/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf"
)
_CJK_FONT_REL = Path("data") / "fonts" / "NotoSansSC-Regular.otf"


def _cjk_font_path() -> Path:
    return _PROJECT_ROOT / _CJK_FONT_REL


def _ensure_cjk_font_file_sync() -> None:
    """Cache Noto Sans SC under data/fonts/ for matplotlib CJK in the sandbox child."""
    dest = _cjk_font_path()
    if dest.is_file() and dest.stat().st_size > 1_000_000:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    import httpx

    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        r = client.get(_CJK_FONT_URL)
        r.raise_for_status()
        dest.write_bytes(r.content)
    log.info("Cached CJK font for code executor at %s", dest)


def _run_executor_sync(
    payload: bytes, cwd: str, env: Dict[str, str], wall_sec: int
) -> Tuple[bytes, bytes, int]:
    """Run the sandbox child in a worker thread (avoids Windows asyncio subprocess PIPE bugs)."""
    completed = subprocess.run(
        [sys.executable, "-u", "-m", "app.runtime.code_executor_child"],
        input=payload,
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=wall_sec,
        check=False,
    )
    return (completed.stdout or b""), (completed.stderr or b""), int(completed.returncode)


class CodeService:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    async def execute_python(
        self,
        code: str,
        timeout_sec: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self.settings.CODE_EXEC_ENABLED:
            return {
                "status": "disabled",
                "stdout": "",
                "stderr": "",
                "images_base64": [],
                "result": None,
                "error": "Code execution disabled (set CODE_EXEC_ENABLED=true)",
            }

        try:
            validate_user_code(code)
        except UnsafeCodeError as e:
            return {
                "status": "rejected",
                "stdout": "",
                "stderr": "",
                "images_base64": [],
                "result": None,
                "error": str(e),
            }

        timeout = timeout_sec if timeout_sec is not None else self.settings.CODE_EXEC_TIMEOUT_SEC
        env = os.environ.copy()
        env["CODE_EXEC_CPU_SEC"] = str(self.settings.CODE_EXEC_CPU_SEC)
        env["CODE_EXEC_MAX_MEMORY_MB"] = str(self.settings.CODE_EXEC_MAX_MEMORY_MB)
        env["PYTHONHASHSEED"] = "0"
        env["MPLBACKEND"] = "Agg"

        if "matplotlib" in code.lower():
            try:
                await asyncio.to_thread(_ensure_cjk_font_file_sync)
            except Exception as e:
                log.warning("Could not cache CJK font (matplotlib may still work for Latin): %s", e)

        payload = json.dumps({"code": code}, ensure_ascii=False).encode("utf-8")
        wall = timeout + 5

        try:
            out_b, err_b, _rc = await asyncio.wait_for(
                asyncio.to_thread(_run_executor_sync, payload, str(_PROJECT_ROOT), env, wall),
                timeout=wall + 10,
            )
        except subprocess.TimeoutExpired as e:
            err_t = (e.stderr or b"").decode("utf-8", errors="replace")
            out_t = (e.stdout or b"").decode("utf-8", errors="replace")
            return {
                "status": "timeout",
                "stdout": out_t,
                "stderr": err_t,
                "images_base64": [],
                "result": None,
                "error": f"Exceeded wall-clock timeout ({timeout}s)",
            }
        except asyncio.TimeoutError:
            return {
                "status": "timeout",
                "stdout": "",
                "stderr": "",
                "images_base64": [],
                "result": None,
                "error": f"Exceeded wall-clock timeout ({timeout}s)",
            }
        except Exception as e:
            log.exception("failed to run code executor")
            return {
                "status": "error",
                "stdout": "",
                "stderr": "",
                "images_base64": [],
                "result": None,
                "error": str(e),
            }

        stderr_text = (err_b or b"").decode("utf-8", errors="replace")
        raw_out = (out_b or b"").decode("utf-8", errors="replace").strip()
        if not raw_out:
            detail = stderr_text.strip() or "Executor produced empty stdout (subprocess may have failed to start)"
            log.warning("code executor empty stdout; stderr=%r", stderr_text[:2000])
            return {
                "status": "error",
                "stdout": "",
                "stderr": stderr_text,
                "images_base64": [],
                "result": None,
                "error": detail,
            }
        try:
            data = json.loads(raw_out)
        except json.JSONDecodeError:
            return {
                "status": "error",
                "stdout": raw_out[:4000],
                "stderr": stderr_text,
                "images_base64": [],
                "result": None,
                "error": "Invalid JSON from executor subprocess",
            }

        ok = bool(data.get("ok"))
        return {
            "status": "ok" if ok else "error",
            "stdout": data.get("stdout") or "",
            "stderr": (data.get("stderr") or "") + (stderr_text or ""),
            "images_base64": data.get("images_base64") or [],
            "result": data.get("result"),
            "error": data.get("error"),
        }
