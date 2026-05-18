"""
Isolated Python runner (spawned via `python -m app.runtime.code_executor_child`).
Reads JSON from stdin: {"code": "..."}
Writes JSON to stdout: {ok, stdout, stderr, images_base64[], error?, result?}

Resource limits (Unix): RLIMIT_CPU / RLIMIT_AS from environment.
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import traceback
from io import StringIO
from typing import Any, Dict, List


def _apply_unix_limits() -> None:
    if sys.platform == "win32":
        return
    try:
        import resource

        cpu = int(os.environ.get("CODE_EXEC_CPU_SEC", "20"))
        mem_mb = int(os.environ.get("CODE_EXEC_MAX_MEMORY_MB", "512"))
        mem = mem_mb * 1024 * 1024
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        except (ValueError, OSError):
            pass
    except Exception:
        pass


def main() -> None:
    _apply_unix_limits()
    try:
        payload: Dict[str, Any] = json.load(sys.stdin)
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"invalid stdin json: {e}"}))
        sys.exit(1)

    code = payload.get("code") or ""
    if not isinstance(code, str):
        print(json.dumps({"ok": False, "error": "code must be a string"}))
        sys.exit(1)

    preamble = """
import logging
import os
import warnings

import matplotlib
matplotlib.use("Agg")
# SimHei / many CJK fonts are absent in WASM and headless sandboxes; quiet noisy font scans.
for _lg in ("matplotlib", "matplotlib.font_manager", "matplotlib.pyplot", "PIL", "PIL.PngImagePlugin"):
    logging.getLogger(_lg).setLevel(logging.ERROR)
warnings.filterwarnings("ignore", message=r"findfont:.*")
warnings.filterwarnings("ignore", message=r"Glyph .* missing from current font")
warnings.filterwarnings(
    "ignore",
    message=r"FigureCanvasAgg is non-interactive.*cannot be shown",
    category=UserWarning,
)

import matplotlib.pyplot as plt
import numpy as np

# Headless sandbox: there is no display window; figures are serialized after user code runs.
plt.show = lambda *args, **kwargs: None  # type: ignore[assignment]

_cjk_disk = os.path.join(os.getcwd(), "data", "fonts", "NotoSansSC-Regular.otf")
try:
    if os.path.isfile(_cjk_disk):
        import matplotlib.font_manager as _fm

        _fm.fontManager.addfont(_cjk_disk)
        _sans = [
            "Noto Sans SC",
            "Noto Sans CJK SC",
            "SimHei",
            "Microsoft YaHei",
            "DejaVu Sans",
            "Bitstream Vera Sans",
            "Arial",
            "sans-serif",
        ]
    else:
        _sans = ["DejaVu Sans", "DejaVu Sans Mono", "Bitstream Vera Sans", "Arial", "sans-serif"]
    plt.rcParams["font.sans-serif"] = _sans
    plt.rcParams["axes.unicode_minus"] = False
except Exception:
    pass
"""
    old_out, old_err = sys.stdout, sys.stderr
    buf_out, buf_err = StringIO(), StringIO()
    sys.stdout, sys.stderr = buf_out, buf_err
    ns: Dict[str, Any] = {"__name__": "__main__"}
    images: List[str] = []
    ok = True
    err_trace: str | None = None

    try:
        exec(compile(preamble, "<sandbox_preamble>", "exec"), ns, ns)
        exec(compile(code, "<user_code>", "exec"), ns, ns)
    except Exception:
        ok = False
        err_trace = traceback.format_exc()
    finally:
        sys.stdout, sys.stderr = old_out, old_err

    if ok:
        try:
            import matplotlib.pyplot as plt  # noqa: WPS433

            for i in plt.get_fignums():
                fig = plt.figure(i)
                bio = io.BytesIO()
                fig.savefig(bio, format="png", bbox_inches="tight")
                images.append(base64.b64encode(bio.getvalue()).decode("ascii"))
            plt.close("all")
        except Exception:
            ok = False
            err_trace = (err_trace or "") + traceback.format_exc()

    out = {
        "ok": ok and err_trace is None,
        "stdout": buf_out.getvalue(),
        "stderr": buf_err.getvalue(),
        "images_base64": images,
        "result": ns.get("_result"),
        "error": err_trace,
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
