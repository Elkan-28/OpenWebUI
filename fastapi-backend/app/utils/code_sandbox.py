"""
Static analysis guardrails before spawning the code executor subprocess.
This is not a complete security boundary — combine with OS sandboxing / containers for production.
"""

from __future__ import annotations

import ast
from typing import Set

FORBIDDEN_NAMES: Set[str] = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "exit",
    "quit",
    "help",
    "globals",
    "locals",
    "vars",
    "delattr",
    "setattr",
    "memoryview",
    "bytearray",
}

FORBIDDEN_MODULES: Set[str] = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "pty",
    "ctypes",
    "multiprocessing",
    "threading",
    "signal",
    "importlib",
    "pathlib",
    "pickle",
    "marshal",
    "sqlite3",
    "http",
    "urllib",
    "requests",
    "ftplib",
    "smtplib",
    "ssl",
    "tempfile",
    "glob",
    "pwd",
    "grp",
}

ALLOWED_MODULES: Set[str] = {
    "math",
    "json",
    "re",
    "datetime",
    "itertools",
    "functools",
    "statistics",
    "decimal",
    "fractions",
    "string",
    "io",
    "base64",
    "hashlib",
    "copy",
    "typing",
    "collections",
    "random",
    "matplotlib",
    "matplotlib.pyplot",
    "numpy",
    "mpl_toolkits",
}


class UnsafeCodeError(ValueError):
    pass


def validate_user_code(source: str) -> None:
    try:
        tree = ast.parse(source, mode="exec")
    except SyntaxError as e:
        raise UnsafeCodeError(f"Syntax error: {e}") from e

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                base = (alias.name or "").split(".")[0]
                if base in FORBIDDEN_MODULES:
                    raise UnsafeCodeError(f"Import of forbidden module: {base}")
                if base and base not in ALLOWED_MODULES:
                    raise UnsafeCodeError(f"Import not allowed: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            base = mod.split(".")[0] if mod else ""
            if base in FORBIDDEN_MODULES:
                raise UnsafeCodeError(f"Import from forbidden module: {mod}")
            if base and base not in ALLOWED_MODULES:
                raise UnsafeCodeError(f"Import from module not allowed: {mod}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_NAMES:
                raise UnsafeCodeError(f"Call to forbidden builtin: {node.func.id}")
