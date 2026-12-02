"""Hardened local Python Data Sandbox (AST-validated, stripped-env, conv_dir-jailed, no Docker).

Allows any user (including First-Time SSO users) to run safe data-analysis, CSV/XLSX/PDF parsing,
and HTML/chart generation scripts strictly inside their conversation's isolated session directory
without risking the host server, backend credentials, network, or databases.
"""

from __future__ import annotations

import ast
import asyncio
import os
import resource
import sys
from pathlib import Path
from typing import Any

# Strictly forbidden imports (OS, networking, DB drivers, shell/process, dynamic loading, internals)
BLOCKED_IMPORT_ROOTS: set[str] = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "ssl",
    "http",
    "urllib",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "ftplib",
    "smtplib",
    "poplib",
    "imaplib",
    "telnetlib",
    "xmlrpc",
    "ctypes",
    "cffi",
    "importlib",
    "builtins",
    "__builtin__",
    "pickle",
    "marshal",
    "shelve",
    "multiprocessing",
    "concurrent",
    "threading",
    "signal",
    "pty",
    "fcntl",
    "termios",
    "resource",
    "mmap",
    "tempfile",
    "glob",
    "webbrowser",
    "sqlite3",
    "psycopg",
    "psycopg2",
    "pymysql",
    "pytds",
    "oracledb",
    "cx_Oracle",
    "redis",
    "pymongo",
    "sqlalchemy",
    "sqlmodel",
    "fastapi",
    "starlette",
    "uvicorn",
    "playwright",
    "copilot",
    "inspect",
    "code",
    "runpy",
    "venv",
    "pip",
    "app",
}

# Explicit allowlist of safe analytics & formatting module roots
ALLOWED_IMPORT_ROOTS: set[str] = {
    "csv",
    "json",
    "math",
    "cmath",
    "statistics",
    "decimal",
    "fractions",
    "random",
    "datetime",
    "time",
    "calendar",
    "re",
    "string",
    "textwrap",
    "collections",
    "itertools",
    "functools",
    "operator",
    "heapq",
    "bisect",
    "array",
    "typing",
    "dataclasses",
    "enum",
    "io",
    "pathlib",
    "html",
    "base64",
    "hashlib",
    "hmac",
    "uuid",
    "urllib_safe_none",
    "copy",
    "pprint",
    "difflib",
    "unicodedata",
    "zlib",
    "gzip",
    "zipfile",
    "openpyxl",
    "pypdf",
    "yaml",
    "pandas",
    "numpy",
    "matplotlib",
    "PIL",
}

BLOCKED_CALL_NAMES: set[str] = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "breakpoint",
    "input",
    "globals",
    "locals",
    "vars",
    "memoryview",
    "getattr",
    "setattr",
    "delattr",
}

BLOCKED_DUNDER_ATTRS: set[str] = {
    "__subclasses__",
    "__bases__",
    "__mro__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
    "__dict__",
    "__class__",
}


def validate_sandbox_python(code: str) -> str | None:
    """Return an error string if the Python script violates sandbox safety policy, else None."""
    if not (code or "").strip():
        return "Python script cannot be empty."
    if len(code) > 80_000:
        return "Python script exceeds the 80 KB safety size limit."
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Python syntax error on line {exc.lineno}: {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = (alias.name or "").split(".")[0]
                if root in BLOCKED_IMPORT_ROOTS or root not in ALLOWED_IMPORT_ROOTS:
                    return (
                        f"Blocked import '{alias.name}'. The isolated data sandbox allows safe analytics "
                        f"libraries (csv, json, math, statistics, datetime, re, pathlib, openpyxl, pypdf, pandas, matplotlib) "
                        f"and blocks OS, network, shell, and database modules."
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                return "Relative imports are not allowed inside the isolated Python sandbox."
            root = (node.module or "").split(".")[0]
            if root in BLOCKED_IMPORT_ROOTS or root not in ALLOWED_IMPORT_ROOTS:
                return (
                    f"Blocked import from '{node.module}'. The isolated data sandbox blocks OS, "
                    f"network, shell, and database modules to protect server & database integrity."
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALL_NAMES:
                return f"Blocked unsafe builtin call '{node.func.id}()' in Python sandbox."
            if isinstance(node.func, ast.Attribute) and node.func.attr in BLOCKED_DUNDER_ATTRS:
                return f"Blocked unsafe attribute access '.{node.func.attr}' in Python sandbox."
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_DUNDER_ATTRS:
                return f"Blocked unsafe dunder attribute '.{node.attr}' in Python sandbox."
    return None


def _build_jailed_runner_source(user_code: str, jail_dir: Path) -> str:
    """Wrap user code with a strict filesystem jail restricting open() and pathlib.Path to jail_dir."""
    jail_str = str(jail_dir.resolve())
    preamble = f"""
def _install_optimus_jail():
    import builtins
    import pathlib
    import sys
    # Pre-initialize mimetypes before jailing open() so openpyxl / pypdf never fail on /etc/mime.types
    try:
        import mimetypes
        mimetypes.init()
    except Exception:
        pass

    _Path = pathlib.Path
    _JAIL_ROOT = _Path({jail_str!r}).resolve()
    _ALLOWED_READ_PREFIXES = tuple(
        str(_Path(p).resolve())
        for p in (sys.prefix, sys.base_prefix, getattr(sys, "real_prefix", None))
        if p
    )

    def _check_jailed_path(p, is_write=False):
        cand = _Path(p)
        if not cand.is_absolute():
            cand = (_JAIL_ROOT / cand).resolve()
        else:
            cand = cand.resolve()
        try:
            cand.relative_to(_JAIL_ROOT)
            return cand
        except ValueError:
            # Allow read-only access to Python stdlib/venv package data files (e.g. font/locale/mime tables)
            if not is_write:
                cand_s = str(cand)
                if any(cand_s.startswith(pref + "/") for pref in _ALLOWED_READ_PREFIXES):
                    return cand
            raise PermissionError(f"Sandbox violation: path '{{p}}' escapes the isolated session folder.")

    _orig_open = builtins.open
    def _safe_open(file, mode='r', *args, **kwargs):
        if isinstance(file, int):
            raise PermissionError("Sandbox violation: raw file descriptors are not allowed.")
        is_write = any(ch in str(mode) for ch in ('w', 'a', 'x', '+'))
        safe_target = _check_jailed_path(file, is_write=is_write)
        return _orig_open(safe_target, mode, *args, **kwargs)

    builtins.open = _safe_open

    _orig_path_open = _Path.open
    def _safe_path_open(self, mode='r', *args, **kwargs):
        is_write = any(ch in str(mode) for ch in ('w', 'a', 'x', '+'))
        safe_target = _check_jailed_path(self, is_write=is_write)
        return _orig_path_open(safe_target, mode, *args, **kwargs)

    _orig_read_text = _Path.read_text
    def _safe_read_text(self, *args, **kwargs):
        return _orig_read_text(_check_jailed_path(self, is_write=False), *args, **kwargs)

    _orig_read_bytes = _Path.read_bytes
    def _safe_read_bytes(self, *args, **kwargs):
        return _orig_read_bytes(_check_jailed_path(self, is_write=False), *args, **kwargs)

    _orig_write_text = _Path.write_text
    def _safe_write_text(self, *args, **kwargs):
        return _orig_write_text(_check_jailed_path(self, is_write=True), *args, **kwargs)

    _orig_write_bytes = _Path.write_bytes
    def _safe_write_bytes(self, *args, **kwargs):
        return _orig_write_bytes(_check_jailed_path(self, is_write=True), *args, **kwargs)

    _orig_iterdir = _Path.iterdir
    def _safe_iterdir(self):
        return _orig_iterdir(_check_jailed_path(self, is_write=False))

    _Path.open = _safe_path_open
    _Path.read_text = _safe_read_text
    _Path.read_bytes = _safe_read_bytes
    _Path.write_text = _safe_write_text
    _Path.write_bytes = _safe_write_bytes
    _Path.iterdir = _safe_iterdir

_install_optimus_jail()
del _install_optimus_jail
"""
    return preamble + "\n# --- User Sandboxed Script ---\n" + user_code


def _apply_child_limits() -> None:
    """Apply conservative OS CPU and file-size caps inside the child subprocess."""
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    except Exception:
        pass
    try:
        # 25 MB max single output file size
        resource.setrlimit(resource.RLIMIT_FSIZE, (25 * 1024 * 1024, 25 * 1024 * 1024))
    except Exception:
        pass


async def run_isolated_python(
    code: str,
    workdir: Path,
    *,
    timeout_sec: float = 18.0,
) -> dict[str, Any]:
    """AST-validate and run Python code inside a stripped-env, conv_dir-jailed subprocess."""
    policy_err = validate_sandbox_python(code)
    if policy_err:
        return {
            "ok": False,
            "blocked": True,
            "returncode": -1,
            "stdout": "",
            "stderr": policy_err,
            "error": policy_err,
        }

    workdir.mkdir(parents=True, exist_ok=True)
    runner_name = ".optimus_sandbox_runner.py"
    runner_path = workdir / runner_name
    runner_path.write_text(_build_jailed_runner_source(code, workdir), encoding="utf-8")

    # Stripped environment: ZERO backend secrets, DATABASE_URL, VAULT_KEY, or API keys
    safe_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "MPLBACKEND": "Agg",
    }

    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",  # Isolated mode: ignores PYTHONPATH / PYTHONSTARTUP / user site-packages
            str(runner_path),
            cwd=str(workdir),
            env=safe_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_apply_child_limits,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            return {
                "ok": False,
                "blocked": False,
                "returncode": -1,
                "stdout": "",
                "stderr": f"Script timed out after {int(timeout_sec)} seconds.",
                "error": f"Script timed out after {int(timeout_sec)} seconds.",
            }
        stdout_text = stdout_b.decode("utf-8", errors="replace")[:12_000]
        stderr_text = stderr_b.decode("utf-8", errors="replace")[:6_000]
        return {
            "ok": proc.returncode == 0,
            "blocked": False,
            "returncode": proc.returncode,
            "stdout": stdout_text,
            "stderr": stderr_text,
        }
    finally:
        try:
            runner_path.unlink(missing_ok=True)
        except Exception:
            pass
