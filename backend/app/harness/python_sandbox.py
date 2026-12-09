"""Hardened local Python Data Sandbox (AST-validated, per-session .venv, stripped-env, conv_dir-jailed).

Allows users to run data-analysis, CSV/XLSX/PDF parsing, anomaly detection, and HTML/chart
generation scripts strictly inside their conversation's isolated session directory:
- Every file read/write is strictly jailed to the current session sandbox folder (`workdir`).
- User-approved third-party libraries are installed strictly inside `workdir/.venv` (never host venv).
- Backend credentials, DATABASE_URL, Vault keys, OS/network/DB modules, and parent/sibling folders
  are completely unreachable.
"""

from __future__ import annotations

import ast
import asyncio
import os
import re
import resource
import shutil
import sys
from pathlib import Path
from typing import Any

# Strictly forbidden imports (OS, networking, DB drivers, shell/process, dynamic loading, host internals)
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
    "paramiko",
    "fabric",
    "boto3",
    "botocore",
    "docker",
    "kubernetes",
    "psutil",
}

# Explicit allowlist of safe analytics, math, formatting, and data-science module roots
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
    "typing_extensions",
    "dataclasses",
    "enum",
    "io",
    "pathlib",
    "html",
    "base64",
    "hashlib",
    "hmac",
    "uuid",
    "copy",
    "pprint",
    "difflib",
    "unicodedata",
    "zlib",
    "gzip",
    "zipfile",
    "warnings",
    "struct",
    "codecs",
    "secrets",
    "xml",
    "tomllib",
    "configparser",
    "zoneinfo",
    "pytz",
    "dateutil",
    "openpyxl",
    "pypdf",
    "yaml",
    "pandas",
    "numpy",
    "scipy",
    "matplotlib",
    "seaborn",
    "sklearn",
    "statsmodels",
    "tabulate",
    "plotly",
    "polars",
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

_PKG_SPEC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}(?:[=<>!~]=?[A-Za-z0-9._*+-]{1,32})?$")
_MOD_NOT_FOUND_RE = re.compile(r"ModuleNotFoundError:\s+No module named ['\"]([^'\"]+)['\"]")


def session_venv_dir(workdir: Path) -> Path:
    return (workdir.resolve() / ".venv").resolve()


def session_venv_python(workdir: Path) -> Path | None:
    venv = session_venv_dir(workdir)
    for rel in ("bin/python", "bin/python3", "Scripts/python.exe"):
        cand = venv / rel
        if cand.exists() and cand.is_file():
            return cand
    return None


def _session_venv_site_packages(workdir: Path) -> list[Path]:
    venv = session_venv_dir(workdir)
    if not venv.exists():
        return []
    out: list[Path] = []
    for p in venv.glob("lib/python*/site-packages"):
        if p.is_dir():
            out.append(p.resolve())
    win_sp = venv / "Lib" / "site-packages"
    if win_sp.is_dir():
        out.append(win_sp.resolve())
    return out


def list_session_venv_modules(workdir: Path | None) -> set[str]:
    """Return safe top-level importable module names from the current session's .venv and local .py files."""
    if workdir is None or not workdir.exists():
        return set()
    mods: set[str] = set()
    # Local .py modules created strictly inside the current session sandbox folder
    for p in workdir.iterdir():
        if p.is_file() and p.suffix == ".py" and not p.name.startswith("."):
            mods.add(p.stem)
    # Packages installed inside workdir/.venv/lib/python*/site-packages
    for sp in _session_venv_site_packages(workdir):
        try:
            for item in sp.iterdir():
                name = item.name
                if name.startswith(("_", ".")) or name.endswith((".dist-info", ".egg-info", ".pth")):
                    continue
                root = item.stem if item.is_file() and item.suffix in (".py", ".so", ".pyd") else name
                if root and root not in BLOCKED_IMPORT_ROOTS:
                    mods.add(root)
        except OSError:
            continue
    return mods


def validate_package_spec(spec: str) -> str | None:
    """Validate a single PyPI package spec before installing into the session's isolated .venv."""
    clean = (spec or "").strip()
    if not clean:
        return "Empty package specification."
    if clean.startswith("-") or "://" in clean or "/" in clean or "\\" in clean or "@" in clean:
        return f"Blocked unsafe package spec '{clean}'. Only standard PyPI package names (e.g. 'scipy' or 'numpy==2.1.0') are allowed."
    if not _PKG_SPEC_RE.match(clean):
        return f"Invalid package specification '{clean}'."
    base = re.split(r"[=<>!~]", clean, maxsplit=1)[0].strip().lower().replace("-", "_")
    if base in BLOCKED_IMPORT_ROOTS or base in {"pip", "setuptools", "wheel", "uv", "virtualenv", "pycurl", "curl_cffi", "scapy"}:
        return f"Blocked restricted package '{clean}'. Network, OS, shell, and database driver packages cannot be installed in the sandbox."
    return None


def _find_uv_binary() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    for cand in (Path.home() / ".local" / "bin" / "uv", Path("/usr/local/bin/uv"), Path("/opt/homebrew/bin/uv")):
        if cand.exists() and cand.is_file():
            return str(cand)
    return None


async def install_session_venv_packages(
    packages: list[str],
    workdir: Path,
    *,
    timeout_sec: float = 90.0,
) -> dict[str, Any]:
    """Create (if needed) and install user-approved Python packages strictly inside `workdir/.venv`."""
    cleaned = [str(p).strip() for p in (packages or []) if str(p).strip()]
    if not cleaned:
        return {"ok": False, "error": "Provide at least one Python package name to install."}
    if len(cleaned) > 12:
        return {"ok": False, "error": "Maximum 12 packages may be installed in a single approval request."}

    for spec in cleaned:
        err = validate_package_spec(spec)
        if err:
            return {"ok": False, "blocked": True, "error": err}

    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    venv_dir = session_venv_dir(workdir)
    cache_dir = venv_dir / ".cache"

    # Stripped environment: ZERO backend secrets, DATABASE_URL, API keys; caches stay inside session .venv
    install_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "UV_CACHE_DIR": str(cache_dir),
        "PIP_CACHE_DIR": str(cache_dir),
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    # Preserve corporate proxy env vars if present so PyPI works behind enterprise proxies
    for proxy_key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        if os.environ.get(proxy_key):
            install_env[proxy_key] = os.environ[proxy_key]

    uv_bin = _find_uv_binary()

    # Step 1: Create isolated per-session venv inside `workdir/.venv`
    venv_py = session_venv_python(workdir)
    if venv_py is None:
        create_cmd = (
            [uv_bin, "venv", str(venv_dir), "--python", sys.executable]
            if uv_bin
            else [sys.executable, "-m", "venv", str(venv_dir)]
        )
        proc = await asyncio.create_subprocess_exec(
            *create_cmd,
            cwd=str(workdir),
            env=install_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=45.0)
        except asyncio.TimeoutError:
            proc.kill()
            return {"ok": False, "error": "Timed out creating isolated session virtual environment."}
        if proc.returncode != 0:
            msg = (err_b or out_b).decode("utf-8", errors="replace")[:1200]
            return {"ok": False, "error": f"Failed to initialize session .venv: {msg}"}
        venv_py = session_venv_python(workdir)
        if venv_py is None:
            return {"ok": False, "error": "Session .venv was created but Python interpreter was not found."}

    # Step 2: Install requested packages strictly into `workdir/.venv`
    if uv_bin:
        inst_cmd = [uv_bin, "pip", "install", "--python", str(venv_py), *cleaned]
    else:
        inst_cmd = [str(venv_py), "-m", "pip", "install", "--no-input", *cleaned]

    proc = await asyncio.create_subprocess_exec(
        *inst_cmd,
        cwd=str(workdir),
        env=install_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        proc.kill()
        return {"ok": False, "error": f"Package installation timed out after {int(timeout_sec)} seconds."}

    stdout_txt = stdout_b.decode("utf-8", errors="replace")[:3000]
    stderr_txt = stderr_b.decode("utf-8", errors="replace")[:3000]
    if proc.returncode != 0:
        return {
            "ok": False,
            "returncode": proc.returncode,
            "packages": cleaned,
            "stdout": stdout_txt,
            "stderr": stderr_txt,
            "error": stderr_txt or stdout_txt or "Package installation failed.",
        }

    return {
        "ok": True,
        "returncode": 0,
        "packages": cleaned,
        "venv": ".venv",
        "installed_modules": sorted(list_session_venv_modules(workdir))[:60],
        "stdout": stdout_txt,
        "stderr": stderr_txt,
    }


def check_shell_sandbox_containment(command: str) -> str | None:
    """Block shell commands that reference paths outside the current session sandbox folder."""
    cmd = (command or "").strip()
    if not cmd:
        return "Shell command cannot be empty."
    # Block parent directory traversal (`..`)
    if re.search(r"(?:^|[\s'\"=/;(|&`])\.\.(?:$|[/\s'\"|&;)`])", cmd):
        return "Access outside the current session sandbox folder ('..') is not permitted."
    # Block tilde / $HOME escape
    if re.search(r"(?:^|[\s'\"=;(|&])~(?:/|\w|$)", cmd):
        return "Access to home directories ('~') outside the current session sandbox folder is not permitted."
    # Block absolute filesystem paths (allow /dev/null and harmless flags like /s in regex)
    for m in re.finditer(
        r"(?:^|[\s'\"=;(|&<>])(/(?:etc|var|usr|opt|home|Users|root|tmp|private|System|Library|Applications|proc|sys|mnt|Volumes|bin|sbin|boot|srv)(?:/[^\s'\"|&;<>)]*)?)",
        cmd,
    ):
        return f"Access to host path '{m.group(1)}' outside the current session sandbox folder is not permitted."
    # Block environment dumping that could leak anything unexpected
    if re.search(r"\b(?:printenv|env)\b", cmd):
        return "Inspecting host environment variables is not permitted in the session sandbox."
    return None


def validate_sandbox_python(code: str, workdir: Path | None = None) -> str | None:
    """Return an error string if the Python script violates sandbox safety policy, else None."""
    if not (code or "").strip():
        return "Python script cannot be empty."
    if len(code) > 80_000:
        return "Python script exceeds the 80 KB safety size limit."
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Python syntax error on line {exc.lineno}: {exc.msg}"

    session_mods = list_session_venv_modules(workdir)
    allowed_roots = ALLOWED_IMPORT_ROOTS | session_mods

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = (alias.name or "").split(".")[0]
                if root in BLOCKED_IMPORT_ROOTS:
                    if root == "runpy":
                        return (
                            "Blocked import 'runpy'. To execute a Python file saved in this session sandbox, "
                            "pass `filename='<script>.py'` directly to `run_python_script` (or import the local module directly)."
                        )
                    return (
                        f"Blocked import '{alias.name}'. The isolated session sandbox blocks OS, network, "
                        f"shell, and database modules to protect the host and other users."
                    )
                if root not in allowed_roots:
                    return (
                        f"Module '{alias.name}' is not installed in this session's isolated sandbox .venv yet. "
                        f"Call `install_sandbox_packages(packages=['{root}'], reason='...')` to request user approval "
                        f"to install it into this session's isolated `.venv`, then re-run `run_python_script`."
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                return "Relative imports are not allowed inside the isolated Python sandbox."
            root = (node.module or "").split(".")[0]
            if root in BLOCKED_IMPORT_ROOTS:
                return (
                    f"Blocked import from '{node.module}'. The isolated session sandbox blocks OS, "
                    f"network, shell, and database modules to protect server & database integrity."
                )
            if root not in allowed_roots:
                return (
                    f"Module '{node.module}' is not installed in this session's isolated sandbox .venv yet. "
                    f"Call `install_sandbox_packages(packages=['{root}'], reason='...')` to request user approval "
                    f"to install it into this session's isolated `.venv`, then re-run `run_python_script`."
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


def _build_jailed_runner_source(user_code: str, jail_dir: Path, extra_site_packages: list[Path]) -> str:
    """Wrap user code with a strict filesystem jail restricting all I/O to jail_dir."""
    jail_str = str(jail_dir.resolve())
    venv_str = str(session_venv_dir(jail_dir))
    extra_sp_strs = [str(p.resolve()) for p in extra_site_packages]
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
    _VENV_ROOT = _Path({venv_str!r}).resolve()

    # Allow importing local session .py files and session .venv site-packages even under python -I
    for _sp in {extra_sp_strs!r}:
        if _sp not in sys.path:
            sys.path.insert(0, _sp)
    if str(_JAIL_ROOT) not in sys.path:
        sys.path.insert(0, str(_JAIL_ROOT))

    _ALLOWED_READ_PREFIXES = tuple(
        str(_Path(p).resolve())
        for p in (sys.prefix, sys.base_prefix, getattr(sys, "real_prefix", None), _VENV_ROOT)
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
            if is_write:
                # Never allow scripts to mutate .venv binaries/packages directly
                try:
                    cand.relative_to(_VENV_ROOT)
                    raise PermissionError("Sandbox violation: writing inside .venv is not permitted.")
                except ValueError:
                    pass
            return cand
        except ValueError:
            # Read-only access to Python stdlib / venv package data files (e.g. font/locale/mime tables)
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

    _orig_glob = _Path.glob
    def _safe_glob(self, pattern, *args, **kwargs):
        return _orig_glob(_check_jailed_path(self, is_write=False), pattern, *args, **kwargs)

    _orig_rglob = _Path.rglob
    def _safe_rglob(self, pattern, *args, **kwargs):
        return _orig_rglob(_check_jailed_path(self, is_write=False), pattern, *args, **kwargs)

    _orig_mkdir = _Path.mkdir
    def _safe_mkdir(self, *args, **kwargs):
        return _orig_mkdir(_check_jailed_path(self, is_write=True), *args, **kwargs)

    _orig_unlink = _Path.unlink
    def _safe_unlink(self, *args, **kwargs):
        return _orig_unlink(_check_jailed_path(self, is_write=True), *args, **kwargs)

    _orig_rmdir = _Path.rmdir
    def _safe_rmdir(self, *args, **kwargs):
        return _orig_rmdir(_check_jailed_path(self, is_write=True), *args, **kwargs)

    _orig_rename = _Path.rename
    def _safe_rename(self, target):
        return _orig_rename(_check_jailed_path(self, is_write=True), _check_jailed_path(target, is_write=True))

    _orig_replace = _Path.replace
    def _safe_replace(self, target):
        return _orig_replace(_check_jailed_path(self, is_write=True), _check_jailed_path(target, is_write=True))

    def _deny_link(self, *args, **kwargs):
        raise PermissionError("Sandbox violation: creating symlinks or hardlinks is not allowed.")

    _Path.open = _safe_path_open
    _Path.read_text = _safe_read_text
    _Path.read_bytes = _safe_read_bytes
    _Path.write_text = _safe_write_text
    _Path.write_bytes = _safe_write_bytes
    _Path.iterdir = _safe_iterdir
    _Path.glob = _safe_glob
    _Path.rglob = _safe_rglob
    _Path.mkdir = _safe_mkdir
    _Path.unlink = _safe_unlink
    _Path.rmdir = _safe_rmdir
    _Path.rename = _safe_rename
    _Path.replace = _safe_replace
    _Path.symlink_to = _deny_link
    _Path.hardlink_to = _deny_link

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
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)

    policy_err = validate_sandbox_python(code, workdir=workdir)
    if policy_err:
        return {
            "ok": False,
            "blocked": True,
            "returncode": -1,
            "stdout": "",
            "stderr": policy_err,
            "error": policy_err,
        }

    venv_py = session_venv_python(workdir)
    extra_site_packages = _session_venv_site_packages(workdir)
    python_exe = str(venv_py) if venv_py else sys.executable

    runner_name = ".optimus_sandbox_runner.py"
    runner_path = workdir / runner_name
    runner_path.write_text(_build_jailed_runner_source(code, workdir, extra_site_packages), encoding="utf-8")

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
            python_exe,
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
        res: dict[str, Any] = {
            "ok": proc.returncode == 0,
            "blocked": False,
            "returncode": proc.returncode,
            "stdout": stdout_text,
            "stderr": stderr_text,
        }
        if proc.returncode != 0 and stderr_text:
            m = _MOD_NOT_FOUND_RE.search(stderr_text)
            if m:
                missing_root = m.group(1).split(".")[0]
                if missing_root not in BLOCKED_IMPORT_ROOTS:
                    res["missing_module"] = missing_root
                    res["hint"] = (
                        f"Module '{missing_root}' is not installed in this session's isolated .venv yet. "
                        f"Call `install_sandbox_packages(packages=['{missing_root}'], reason='...')` to ask the user "
                        f"for approval to install it into this session's `.venv`, then re-run `run_python_script`."
                    )
        return res
    finally:
        try:
            runner_path.unlink(missing_ok=True)
        except Exception:
            pass
