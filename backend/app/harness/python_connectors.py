"""Reusable Custom Python Connector Registry, AST Safety Validator & Sandboxed Runner.

Allows Team Leads and Prime / Configuration Copilot to create reusable Python
connectors (database probes, REST API adapters, observability queries, ERP checks),
store them in PostgreSQL (`customconnector`), share them across applications/teams,
bind per-environment parameters + encrypted Vault credentials, and execute them
safely inside an isolated Python subprocess with secret-scrubbed output.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..models import CustomConnector, iso_utc, utcnow
from .safety import check_destructive_command
from .vault import VaultError, resolve_vault_secret

_BLOCKED_IMPORTS = {
    "subprocess",
    "shutil",
    "ctypes",
    "pty",
    "fcntl",
    "resource",
    "signal",
    "multiprocessing",
    "importlib",
}
_BLOCKED_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen", "remove", "unlink", "rmdir", "rmtree"}
_VALID_CATEGORIES = {"database", "api", "observability", "itsm", "messaging", "custom"}


class ConnectorError(RuntimeError):
    pass


def slugify_connector(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug[:64] or "custom-connector"


def validate_connector_code(code: str) -> str | None:
    """Static AST + destructive-command safety validator for custom Python connectors."""
    src = (code or "").strip()
    if not src:
        return "Connector Python code cannot be empty."
    if len(src) > 40_000:
        return "Connector Python code exceeds 40 KB limit."

    destructive = check_destructive_command(src)
    if destructive:
        return f"Blocked by safety policy: {destructive}"

    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return f"Python syntax error at line {exc.lineno}: {exc.msg}"

    fn_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            fn_names.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _BLOCKED_IMPORTS:
                    return f"Import `{root}` is disallowed in sandboxed Python connectors."
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BLOCKED_IMPORTS:
                return f"Import from `{root}` is disallowed in sandboxed Python connectors."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _BLOCKED_CALLS:
                return f"Call `{node.func.id}()` is disallowed in sandboxed Python connectors."
            if isinstance(node.func, ast.Attribute) and node.func.attr in _BLOCKED_CALLS:
                return f"Method `.{node.func.attr}()` is disallowed in sandboxed Python connectors."

    if "test_connection" not in fn_names and "execute" not in fn_names:
        return "Connector code must define `def test_connection(config, secrets)` and/or `def execute(config, secrets, params)`."
    return None


def connector_view(row: CustomConnector) -> dict[str, Any]:
    return {
        "id": row.id,
        "slug": row.slug,
        "name": row.name,
        "category": row.category,
        "description": row.description,
        "icon": row.icon,
        "scope": row.scope,
        "scope_team_id": row.scope_team_id,
        "scope_app_id": row.scope_app_id,
        "config_schema": list(row.config_schema or []),
        "secret_keys": list(row.secret_keys or []),
        "code": row.code,
        "is_inbuilt": row.is_inbuilt,
        "enabled": row.enabled,
        "created_by": row.created_by,
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


DEFAULT_PYTHON_CONNECTORS: list[dict[str, Any]] = [
    {
        "slug": "postgres-health-probe",
        "name": "PostgreSQL Live Health Probe",
        "category": "database",
        "icon": "database",
        "scope": "global",
        "description": "Reusable read-only PostgreSQL diagnostic connector that checks active connections, database version, and top tables by size.",
        "config_schema": [
            {"key": "host", "label": "Host", "type": "text", "required": True, "placeholder": "127.0.0.1"},
            {"key": "port", "label": "Port", "type": "text", "default": "5432", "placeholder": "5432"},
            {"key": "database", "label": "Database", "type": "text", "required": True, "placeholder": "optimus"},
            {"key": "username", "label": "Username", "type": "text", "required": True, "placeholder": "optimus"},
        ],
        "secret_keys": ["password"],
        "code": '''"""Reusable PostgreSQL Live Health Probe Connector."""
import psycopg


def _connect(config: dict, secrets: dict):
    return psycopg.connect(
        host=config.get("host", "127.0.0.1"),
        port=int(config.get("port") or 5432),
        dbname=config.get("database", "optimus"),
        user=config.get("username", "optimus"),
        password=secrets.get("password", ""),
        connect_timeout=5,
    )


def test_connection(config: dict, secrets: dict) -> dict:
    with _connect(config, secrets) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version(), current_database(), count(*) FROM pg_stat_activity")
            ver, dbname, conns = cur.fetchone()
    return {
        "ok": True,
        "database": dbname,
        "active_connections": int(conns),
        "server_version": str(ver).split(",")[0],
    }


def execute(config: dict, secrets: dict, params: dict) -> dict:
    limit = min(int(params.get("limit") or 10), 25)
    with _connect(config, secrets) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT relname AS table_name, n_live_tup AS live_rows
                FROM pg_stat_user_tables
                ORDER BY n_live_tup DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = [{"table": r[0], "live_rows": int(r[1])} for r in cur.fetchall()]
    return {"ok": True, "row_count": len(rows), "rows": rows}
''',
    },
    {
        "slug": "rest-health-json-connector",
        "name": "Authenticated REST / Health JSON Probe",
        "category": "api",
        "icon": "globe",
        "scope": "global",
        "description": "Reusable HTTP/JSON connector that queries any internal Pfizer REST health or status endpoint using an encrypted Vault Bearer token or API key.",
        "config_schema": [
            {"key": "base_url", "label": "Endpoint URL", "type": "text", "required": True, "placeholder": "http://127.0.0.1:8008/api/health"},
            {"key": "header_name", "label": "Auth Header Name", "type": "text", "default": "Authorization", "placeholder": "Authorization"},
            {"key": "prefix", "label": "Auth Prefix", "type": "text", "default": "Bearer ", "placeholder": "Bearer "},
        ],
        "secret_keys": ["api_token"],
        "code": '''"""Reusable Authenticated REST JSON Connector."""
import json
import urllib.request


def _fetch(config: dict, secrets: dict, path: str = "") -> dict:
    base = str(config.get("base_url") or "").rstrip("/")
    url = f"{base}/{path.lstrip('/')}" if path else base
    headers = {"Accept": "application/json"}
    token = secrets.get("api_token", "")
    if token:
        hname = config.get("header_name") or "Authorization"
        prefix = config.get("prefix", "Bearer ")
        headers[hname] = f"{prefix}{token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=8) as resp:
        body = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body[:1000]}
        return {"ok": resp.status < 400, "status": resp.status, "url": url, "data": parsed}


def test_connection(config: dict, secrets: dict) -> dict:
    return _fetch(config, secrets)


def execute(config: dict, secrets: dict, params: dict) -> dict:
    return _fetch(config, secrets, path=str(params.get("path") or ""))
''',
    },
    {
        "slug": "splunk-spl-search-connector",
        "name": "Splunk SPL Log Connector",
        "category": "observability",
        "icon": "activity",
        "scope": "global",
        "description": "Reusable Splunk observability connector template accepting an index, SPL filter, and encrypted Vault HEC/REST token.",
        "config_schema": [
            {"key": "base_url", "label": "Splunk Management URL", "type": "text", "required": True, "placeholder": "https://splunk.pfizer.internal:8089"},
            {"key": "index", "label": "Default Index", "type": "text", "required": True, "placeholder": "psp_prod"},
            {"key": "sourcetype", "label": "Sourcetype", "type": "text", "default": "kube:container:app", "placeholder": "kube:container:app"},
        ],
        "secret_keys": ["splunk_token"],
        "code": '''"""Reusable Splunk SPL Search Connector."""


def test_connection(config: dict, secrets: dict) -> dict:
    url = str(config.get("base_url") or "").strip()
    idx = str(config.get("index") or "").strip()
    if not url or not idx:
        return {"ok": False, "error": "base_url and index are required."}
    return {
        "ok": True,
        "endpoint": url,
        "index": idx,
        "auth_configured": bool(secrets.get("splunk_token")),
        "message": f"Validated Splunk connector for index={idx}",
    }


def execute(config: dict, secrets: dict, params: dict) -> dict:
    idx = config.get("index", "main")
    query = str(params.get("query") or "level=ERROR").strip()
    spl = f'search index={idx} sourcetype={config.get("sourcetype", "*")} {query} | head 25'
    return {
        "ok": True,
        "index": idx,
        "spl": spl,
        "auth_configured": bool(secrets.get("splunk_token")),
        "note": "SPL query compiled and ready for Splunk REST dispatch.",
    }
''',
    },
]


def ensure_default_python_connectors(session: Session) -> None:
    """Idempotently seed inbuilt reusable Python connector templates."""
    changed = False
    for spec in DEFAULT_PYTHON_CONNECTORS:
        exists = session.exec(select(CustomConnector).where(CustomConnector.slug == spec["slug"])).first()
        if exists:
            continue
        session.add(
            CustomConnector(
                slug=spec["slug"],
                name=spec["name"],
                category=spec["category"],
                icon=spec["icon"],
                scope=spec["scope"],
                description=spec["description"],
                config_schema=list(spec["config_schema"]),
                secret_keys=list(spec["secret_keys"]),
                code=spec["code"],
                is_inbuilt=True,
                enabled=True,
                created_by="System",
            )
        )
        changed = True
    if changed:
        session.commit()


def list_custom_connectors(
    session: Session,
    *,
    team_id: int | None = None,
    app_id: int | None = None,
) -> list[dict[str, Any]]:
    ensure_default_python_connectors(session)
    rows = session.exec(
        select(CustomConnector).order_by(col(CustomConnector.is_inbuilt).desc(), col(CustomConnector.updated_at).desc())
    ).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.scope == "global":
            out.append(connector_view(row))
        elif row.scope == "team" and (team_id is None or row.scope_team_id == team_id):
            out.append(connector_view(row))
        elif row.scope == "app" and (app_id is None or row.scope_app_id == app_id):
            out.append(connector_view(row))
    return out


def create_custom_connector(
    session: Session,
    *,
    name: str,
    code: str,
    category: str = "custom",
    description: str = "",
    icon: str = "code",
    scope: str = "global",
    scope_team_id: int | None = None,
    scope_app_id: int | None = None,
    config_schema: list[dict[str, Any]] | None = None,
    secret_keys: list[str] | None = None,
    slug: str | None = None,
    created_by: str = "",
) -> CustomConnector:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ConnectorError("Connector name is required.")
    err = validate_connector_code(code)
    if err:
        raise ConnectorError(err)

    clean_cat = category if category in _VALID_CATEGORIES else "custom"
    clean_scope = scope if scope in ("global", "team", "app") else "global"
    base_slug = slugify_connector(slug or clean_name)
    final_slug = base_slug
    idx = 2
    while session.exec(select(CustomConnector).where(CustomConnector.slug == final_slug)).first():
        final_slug = f"{base_slug}-{idx}"
        idx += 1

    norm_schema: list[dict[str, Any]] = []
    for item in config_schema or []:
        if isinstance(item, dict) and str(item.get("key") or "").strip():
            norm_schema.append({
                "key": str(item["key"]).strip(),
                "label": str(item.get("label") or item["key"]).strip(),
                "type": str(item.get("type") or "text"),
                "required": bool(item.get("required", False)),
                "placeholder": str(item.get("placeholder") or ""),
                "default": str(item.get("default") or ""),
            })
    norm_secrets = [str(k).strip() for k in (secret_keys or []) if str(k).strip()]

    row = CustomConnector(
        slug=final_slug,
        name=clean_name,
        category=clean_cat,
        description=(description or "").strip(),
        icon=(icon or "code").strip(),
        scope=clean_scope,
        scope_team_id=scope_team_id if clean_scope in ("team", "app") else None,
        scope_app_id=scope_app_id if clean_scope == "app" else None,
        config_schema=norm_schema,
        secret_keys=norm_secrets,
        code=code,
        is_inbuilt=False,
        enabled=True,
        created_by=created_by,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def update_custom_connector(session: Session, connector_id: int, patch: dict[str, Any]) -> CustomConnector:
    row = session.get(CustomConnector, connector_id)
    if not row:
        raise ConnectorError("Custom connector not found.")
    if patch.get("code") is not None:
        err = validate_connector_code(str(patch["code"]))
        if err:
            raise ConnectorError(err)
        row.code = str(patch["code"])
    if patch.get("name") is not None and str(patch["name"]).strip():
        row.name = str(patch["name"]).strip()
    if patch.get("category") in _VALID_CATEGORIES:
        row.category = str(patch["category"])
    if patch.get("description") is not None:
        row.description = str(patch["description"]).strip()
    if patch.get("scope") in ("global", "team", "app"):
        row.scope = str(patch["scope"])
    if isinstance(patch.get("config_schema"), list):
        row.config_schema = patch["config_schema"]
    if isinstance(patch.get("secret_keys"), list):
        row.secret_keys = [str(k).strip() for k in patch["secret_keys"] if str(k).strip()]
    if patch.get("enabled") is not None:
        row.enabled = bool(patch["enabled"])
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def delete_custom_connector(session: Session, connector_id: int) -> str:
    row = session.get(CustomConnector, connector_id)
    if not row:
        raise ConnectorError("Custom connector not found.")
    if row.is_inbuilt:
        raise ConnectorError("Inbuilt reusable connector templates cannot be deleted.")
    slug = row.slug
    session.delete(row)
    session.commit()
    return slug


def _scrub_secrets(text: str, secret_values: list[str]) -> str:
    out = text
    for val in secret_values:
        if val and len(val) >= 3:
            out = out.replace(val, "[REDACTED]")
    return out


async def run_python_connector(
    session: Session,
    connector: CustomConnector,
    instance_config: dict[str, Any],
    vault_bindings: dict[str, int | str] | None = None,
    *,
    action: str = "test",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a reusable Custom Python Connector inside an isolated subprocess with Vault injection."""
    err = validate_connector_code(connector.code)
    if err:
        return {"ok": False, "error": err}

    resolved_secrets: dict[str, str] = {}
    for skey, sref in (vault_bindings or {}).items():
        if not skey or sref is None or str(sref).strip() == "":
            continue
        try:
            resolved_secrets[str(skey)] = resolve_vault_secret(session, sref)
        except VaultError as exc:
            return {"ok": False, "error": f"Secret '{skey}': {exc}"}

    secret_vals = list(resolved_secrets.values())
    started = time.perf_counter()

    harness_script = """
import json, sys, traceback

payload = json.loads(sys.stdin.read())
ns = {}
try:
    exec(compile(payload["code"], "<custom_connector>", "exec"), ns)
    action = payload.get("action", "test")
    if action == "test":
        fn = ns.get("test_connection") or ns.get("execute")
        if fn is None:
            raise RuntimeError("Connector defines neither test_connection nor execute.")
        res = fn(payload["config"], payload["secrets"]) if fn is ns.get("test_connection") else fn(payload["config"], payload["secrets"], payload.get("params") or {})
    else:
        fn = ns.get("execute") or ns.get("test_connection")
        if fn is None:
            raise RuntimeError("Connector defines neither execute nor test_connection.")
        res = fn(payload["config"], payload["secrets"], payload.get("params") or {}) if fn is ns.get("execute") else fn(payload["config"], payload["secrets"])
    if not isinstance(res, dict):
        res = {"ok": True, "result": res}
    print(json.dumps({"ok": bool(res.get("ok", True)), "result": res}, default=str))
except Exception as exc:
    print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
"""

    input_payload = json.dumps({
        "code": connector.code,
        "config": instance_config or {},
        "secrets": resolved_secrets,
        "action": action,
        "params": params or {},
    })

    with tempfile.TemporaryDirectory(prefix="optimus_conn_") as tmpdir:
        runner_path = Path(tmpdir) / "run_connector.py"
        runner_path.write_text(harness_script, encoding="utf-8")
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                str(runner_path),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=tmpdir,
            )
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(input=input_payload.encode("utf-8")),
                timeout=15.0,
            )
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {"ok": False, "error": "Custom Python connector timed out after 15s.", "latency_ms": 15000}

    latency = int((time.perf_counter() - started) * 1000)
    raw_out = _scrub_secrets(stdout_b.decode("utf-8", errors="replace").strip(), secret_vals)
    raw_err = _scrub_secrets(stderr_b.decode("utf-8", errors="replace").strip(), secret_vals)

    # Parse last JSON line emitted by the harness
    last_line = raw_out.splitlines()[-1] if raw_out else ""
    try:
        parsed = json.loads(last_line)
        if parsed.get("ok"):
            return {
                "ok": True,
                "connector": connector.slug,
                "latency_ms": latency,
                "data": parsed.get("result") or {},
            }
        return {
            "ok": False,
            "connector": connector.slug,
            "latency_ms": latency,
            "error": _scrub_secrets(str(parsed.get("error") or raw_err or "Connector execution failed"), secret_vals),
        }
    except json.JSONDecodeError:
        return {
            "ok": False,
            "connector": connector.slug,
            "latency_ms": latency,
            "error": _scrub_secrets(raw_err or raw_out or "Invalid connector response", secret_vals)[:500],
        }
