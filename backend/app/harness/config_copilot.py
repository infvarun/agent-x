"""App Configuration Copilot harness.

Powers the embedded Prime assistant on the interactive ReactFlow App Configuration
Canvas, allowing Team Leads & support engineers to:
- Configure ServiceNow & Dynatrace settings
- Store encrypted credentials in the PostgreSQL Credential Vault (`store_vault_secret`)
- Add DBCode-style multi-engine Database Connector nodes (`add_db_connection`)
- Author reusable Custom Python Connectors (`create_python_connector`)
- Attach existing reusable Python Connectors (`attach_reusable_connector`)
- Add extra integrations (Splunk, PagerDuty, CloudWatch, Jira, etc.), App Skills, and Custom Tools
— updating the live ReactFlow canvas in real time.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlmodel import Session, select

from ..auth import is_admin_user, record_audit
from ..models import AgentDefinition, CustomConnector, TeamApplication, User, VaultSecret, iso_utc, utcnow
from .db_connectors import DB_ENGINE_BY_ID
from .environments import ENV_COLOR_PALETTE, get_app_environments, pick_next_unique_color
from .providers import ProviderError, get_provider_registry
from .python_connectors import (
    ConnectorError,
    connector_view,
    create_custom_connector,
    list_custom_connectors,
)
from .runtime import sse
from .vault import (
    VaultError,
    VaultPermissionError,
    create_vault_secret,
    list_vault_secrets,
    vault_secret_view,
)

CONFIG_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "create_environment",
            "description": (
                "Create a new color-coded environment on this application (e.g. Production, Staging, QA, UAT, Dev, DR). "
                "Each environment receives a unique color from the 20-color reserved palette."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Environment name, e.g. 'Production', 'Staging', 'QA', 'UAT', 'DR'."},
                    "color": {"type": "string", "description": "Optional unique hex color from the 20-color palette (auto-assigned if omitted)."},
                    "copy_cmdb_defaults": {"type": "boolean", "description": "Prefill ServiceNow & Dynatrace from CMDB defaults (default true)."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "configure_servicenow",
            "description": "Update ServiceNow Queue name (assignment_group), Business Service, or Service Offering for an environment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name (e.g. Production, Staging, QA)."},
                    "assignment_group": {"type": "string", "description": "ServiceNow queue / assignment group name."},
                    "service": {"type": "string", "description": "Business service name."},
                    "offering": {"type": "string", "description": "Optional service offering."},
                },
                "required": ["environment"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "configure_dynatrace",
            "description": "Set or update the Dynatrace entity ID for an environment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "dynatrace_entity": {"type": "string", "description": "Dynatrace entity ID, e.g. SERVICE-PSP-CHECKOUT."},
                },
                "required": ["environment", "dynatrace_entity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_vault_secrets",
            "description": "List available encrypted Credential Vault secrets for the current environment (names, slugs, masked previews — never raw values).",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Optional environment filter."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "store_vault_secret",
            "description": (
                "Encrypt and save a password, API key, bearer token, or connection string into the environment-scoped PostgreSQL Credential Vault. "
                "Scopes: 'app' (this app + env), 'team' (team + env), 'user' (private to signed-in user), or 'global' (Admins only)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Human-readable secret name, e.g. 'Billing PostgreSQL Password'."},
                    "value": {"type": "string", "description": "Raw secret value to encrypt at rest (never echoed back)."},
                    "secret_type": {
                        "type": "string",
                        "enum": ["password", "api_key", "token", "connection_string", "ssh_key", "certificate"],
                    },
                    "scope": {"type": "string", "enum": ["app", "team", "user", "global"]},
                    "environment": {"type": "string", "description": "Target environment name for this Vault secret."},
                    "description": {"type": "string"},
                },
                "required": ["name", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_db_connection",
            "description": (
                "Add a DBCode-style Database Connector node wired to the Databases port on the App Node for the target environment. "
                "Supports: postgresql, mssql, oracle, mysql, mariadb, sqlite, db2, sap_hana, cockroachdb, tidb, "
                "teradata, snowflake, databricks, bigquery, redshift, clickhouse, duckdb, trino, mongodb, redis, "
                "elasticsearch, dynamodb, neo4j, cassandra. Any inline password is automatically encrypted into the environment Vault."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "name": {"type": "string", "description": "Display name, e.g. 'Payments PostgreSQL' or 'Clinical Oracle DB'."},
                    "db_type": {"type": "string", "description": "Engine ID, e.g. postgresql, oracle, mssql, mysql, snowflake, mongodb, redis, sqlite."},
                    "host": {"type": "string", "description": "Hostname, server endpoint, account identifier, or project ID."},
                    "port": {"type": "string", "description": "Port number (defaults to engine standard port)."},
                    "database": {"type": "string", "description": "Database name, service name/SID, catalog, or file path."},
                    "username": {"type": "string", "description": "Read-only database username."},
                    "schema": {"type": "string", "description": "Optional schema / namespace (e.g. public, dbo)."},
                    "ssl_mode": {"type": "string", "description": "SSL mode: prefer, require, verify-full, disable."},
                    "vault_secret_slug": {"type": "string", "description": "Slug of an existing Credential Vault secret for the password."},
                    "password": {"type": "string", "description": "Optional password supplied by the user — will be encrypted into the Vault automatically."},
                    "detail": {"type": "string", "description": "Optional notes (e.g. read-replica purpose, SLA)."},
                },
                "required": ["environment", "name", "db_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_nas_connection",
            "description": (
                "Add a NAS / File Share / Object Storage connector node (SMB, NFS, S3, Azure Blob, SFTP, SharePoint, EFS, GCS) "
                "wired to the NAS & Storage port on the App Node for the target environment."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "name": {"type": "string", "description": "Display name, e.g. 'Clinical Exports NAS' or 'GxP Archive S3'."},
                    "protocol": {"type": "string", "enum": ["SMB", "NFS", "S3", "Azure Blob", "SFTP", "SharePoint", "EFS", "GCS"]},
                    "host": {"type": "string", "description": "NAS hostname, bucket URI, or server endpoint."},
                    "mount_path": {"type": "string", "description": "Share path, mount point, or bucket prefix, e.g. /mnt/clinical-data or //nas01/exports."},
                    "username": {"type": "string", "description": "Optional service account or access key ID."},
                    "vault_secret_slug": {"type": "string", "description": "Optional Vault secret slug for password/access key."},
                    "password": {"type": "string", "description": "Optional inline secret — auto-encrypted into the environment Vault."},
                    "detail": {"type": "string", "description": "Access mode or usage notes (e.g. Read-only log archive)."},
                },
                "required": ["environment", "name", "protocol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_reusable_connectors",
            "description": "List all reusable Custom Connectors in the shared registry so they can be attached/reused on this application.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_python_connector",
            "description": (
                "Author a new reusable Custom Connector (Python-backed, stored in PostgreSQL so any application/team can reuse it) "
                "and optionally attach an instance node directly onto the Custom Connectors port of the App Node. Code must define "
                "`def test_connection(config: dict, secrets: dict) -> dict` and/or `def execute(config: dict, secrets: dict, params: dict) -> dict`. "
                "Avoid blocked imports (`subprocess`, `shutil`, `ctypes`, `os.system`)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Connector display name, e.g. 'Snowflake SLA Health Connector'."},
                    "category": {"type": "string", "enum": ["database", "api", "observability", "itsm", "messaging", "custom"]},
                    "description": {"type": "string", "description": "What this reusable Custom Connector queries or validates."},
                    "scope": {"type": "string", "enum": ["global", "team", "app"], "description": "Reuse scope (default: global so all teams/apps can reuse it)."},
                    "config_schema": {
                        "type": "array",
                        "description": "List of parameter definitions: [{key, label, type, required, placeholder, default}].",
                        "items": {"type": "object"},
                    },
                    "secret_keys": {
                        "type": "array",
                        "description": "Vault secret keys required at runtime, e.g. ['api_token'] or ['password'].",
                        "items": {"type": "string"},
                    },
                    "code": {"type": "string", "description": "Clean Python 3 source defining test_connection(config, secrets) and execute(config, secrets, params)."},
                    "attach_to_environment": {
                        "type": "string",
                        "description": "Environment name to attach an instance node to (or 'none' to register only).",
                    },
                    "instance_name": {"type": "string", "description": "Optional display name for the attached node on this app's canvas."},
                    "instance_config": {"type": "object", "description": "Concrete config key/values for this app instance."},
                    "vault_bindings": {"type": "object", "description": "Map of secret_key -> vault_secret_slug for this app instance."},
                },
                "required": ["name", "code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attach_reusable_connector",
            "description": "Attach an existing reusable Custom Connector (by slug) onto the target environment canvas with app-specific config & Vault secret bindings.",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "connector_slug": {"type": "string", "description": "Slug of the reusable Custom Connector."},
                    "instance_name": {"type": "string", "description": "Display name on this app's canvas."},
                    "instance_config": {"type": "object", "description": "Key-value parameters matching the connector's config_schema."},
                    "vault_bindings": {"type": "object", "description": "Map of secret_key -> vault_secret_slug."},
                    "detail": {"type": "string"},
                },
                "required": ["environment", "connector_slug"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_available_agents",
            "description": "List all available in-built and custom agents that can be activated for this application.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "configure_app_agents",
            "description": "Activate or deactivate in-built and custom agents for this application (stored in config.enabled_agents).",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled_agents": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Complete list of agent slugs to enable (e.g. ['prime', 'incident-responder', 'data-analyst']).",
                    },
                    "add_agents": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Agent slugs to activate in addition to currently active agents.",
                    },
                    "remove_agents": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Agent slugs to deactivate.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_connection",
            "description": "Add a general enterprise integration (e.g. Splunk, Datadog, PagerDuty, AWS CloudWatch, Jira, GitHub, Kafka, REST API) wired to the Integrations port.",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "name": {"type": "string", "description": "Display name, e.g. 'Splunk Logs' or 'PagerDuty On-Call'."},
                    "type": {
                        "type": "string",
                        "description": "Integration type: Splunk, Datadog, PagerDuty, CloudWatch, Jira, GitHub, Kafka, REST API, etc.",
                    },
                    "endpoint": {"type": "string", "description": "URL, host, ARN, or workspace identifier."},
                    "detail": {"type": "string", "description": "Index, project key, schedule ID, or query scope."},
                    "vault_secret_slug": {"type": "string", "description": "Optional Credential Vault secret slug for authentication."},
                },
                "required": ["environment", "name", "type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_connection",
            "description": "Remove a database, NAS, Custom Connector, or integration node by name from an environment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "environment": {"type": "string", "description": "Target environment name."},
                    "name": {"type": "string"},
                },
                "required": ["environment", "name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_app_skill",
            "description": "Add a named App Skill (operational playbook, triage procedure, or domain knowledge) to this application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short skill title, e.g. 'DB Pool Exhaustion Playbook'."},
                    "description": {"type": "string", "description": "When Prime should apply this skill."},
                    "content": {"type": "string", "description": "Markdown instructions, checks, and escalation guidance."},
                },
                "required": ["name", "description", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_custom_tool",
            "description": "Register a new custom agent tool for this application (e.g. query_splunk_logs, check_idp_health).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Snake_case tool identifier, e.g. query_splunk_logs."},
                    "description": {"type": "string", "description": "Clear description of what the tool inspects or does."},
                    "source": {"type": "string", "description": "Backing system/connection name, e.g. Splunk, REST API, CloudWatch."},
                    "kind": {
                        "type": "string",
                        "enum": ["read", "write"],
                        "description": "read (auto-executed) or write (requires human approval in Agent mode). Default: read.",
                    },
                    "endpoint": {"type": "string", "description": "Optional API endpoint, query template, or command reference."},
                },
                "required": ["name", "description", "source"],
            },
        },
    },
]


def _serialize_app(app: TeamApplication) -> dict[str, Any]:
    cfg = app.config or {}
    envs = get_app_environments(cfg)
    has_configured = any(
        bool(((cfg.get(e["name"]) or {}).get("assignment_group") or "").strip())
        for e in envs
    ) or bool(((cfg.get("Production") or {}).get("assignment_group") or "").strip())
    return {
        "id": app.id,
        "team_id": app.team_id,
        "ci_sys_id": app.ci_sys_id,
        "name": app.name,
        "number": app.number,
        "kind": app.kind,
        "config": cfg,
        "environments": envs,
        "runbook": app.runbook,
        "configured": has_configured,
        "updated_at": iso_utc(app.updated_at),
    }


def _slug_tool(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw.strip().lower()).strip("_")
    return cleaned[:48] or f"custom_tool_{uuid.uuid4().hex[:6]}"


def _find_vault_by_ref(session: Session, ref: str | int | None) -> VaultSecret | None:
    if ref is None or str(ref).strip() == "":
        return None
    if isinstance(ref, int) or str(ref).strip().isdigit():
        row = session.get(VaultSecret, int(ref))
        if row:
            return row
    return session.exec(select(VaultSecret).where(VaultSecret.slug == str(ref).strip())).first()


def _ensure_env_bucket(cfg: dict[str, Any], env_name: str) -> str:
    """Resolve or initialize an environment bucket cleanly inside `cfg`, keeping `cfg['environments']` in sync."""
    envs = get_app_environments(cfg)
    req = (env_name or "").strip()
    if not req:
        req = envs[0]["name"] if envs else "Production"
    # Match existing environment case-insensitively
    for e in envs:
        if e["name"].lower() == req.lower():
            canonical = e["name"]
            cfg.setdefault("environments", envs)
            cfg.setdefault(canonical, {"assignment_group": "", "service": "", "offering": "", "dynatrace_entity": ""})
            cfg[canonical].setdefault("connections", [])
            return canonical
    # Otherwise create the environment with the next unused unique color
    color = pick_next_unique_color(envs)
    new_env = {"id": f"env-{uuid.uuid4().hex[:6]}", "name": req, "color": color}
    envs.append(new_env)
    cfg["environments"] = envs
    defaults = cfg.get("cmdb_defaults") if isinstance(cfg.get("cmdb_defaults"), dict) else {}
    cfg.setdefault(
        req,
        {
            "assignment_group": str(defaults.get("assignment_group") or ""),
            "service": str(defaults.get("service") or ""),
            "offering": str(defaults.get("offering") or ""),
            "dynatrace_entity": str(defaults.get("dynatrace_entity") or ""),
            "connections": [],
        },
    )
    cfg[req].setdefault("connections", [])
    return req


def _apply_config_tool(
    session: Session,
    app: TeamApplication,
    user: User,
    tool_name: str,
    args: dict[str, Any],
    default_env: str = "Production",
) -> tuple[dict[str, Any], dict[str, bool]]:
    """Apply a config copilot tool and return `(result, side_effects_flags)`."""
    flags = {"app_changed": False, "vault_changed": False, "connectors_changed": False}
    user_is_admin = is_admin_user(user)

    # Read-only discovery tools
    if tool_name == "list_vault_secrets":
        req_env = str(args.get("environment") or default_env or "").strip() or None
        items = list_vault_secrets(session, team_id=app.team_id, app_id=app.id, env=req_env, user_id=user.id)
        return {"count": len(items), "environment": req_env or "all", "secrets": items}, flags

    if tool_name == "list_reusable_connectors":
        items = list_custom_connectors(session, team_id=app.team_id, app_id=app.id)
        slim = [
            {
                "id": c["id"],
                "slug": c["slug"],
                "name": c["name"],
                "category": c["category"],
                "scope": c["scope"],
                "description": c["description"],
                "config_schema": c["config_schema"],
                "secret_keys": c["secret_keys"],
            }
            for c in items
        ]
        return {"count": len(slim), "connectors": slim}, flags

    if tool_name == "list_available_agents":
        rows = session.exec(select(AgentDefinition)).all()
        cur_enabled = (app.config or {}).get("enabled_agents")
        agents_out = [
            {
                "slug": a.slug,
                "name": a.name,
                "role": a.role,
                "is_inbuilt": a.kind != "custom",
                "active_for_app": (a.slug in cur_enabled) if isinstance(cur_enabled, list) else bool(a.enabled),
            }
            for a in rows
            if a.enabled
        ]
        return {"count": len(agents_out), "agents": agents_out}, flags

    if tool_name == "store_vault_secret":
        req_scope = str(args.get("scope") or "app").strip().lower()
        req_env = str(args.get("environment") or default_env or "").strip()
        try:
            row = create_vault_secret(
                session,
                name=str(args.get("name") or ""),
                value=str(args.get("value") or ""),
                secret_type=str(args.get("secret_type") or "password"),
                description=str(args.get("description") or f"Stored by Prime for {app.name} ({req_env})"),
                scope=req_scope,
                scope_team_id=app.team_id,
                scope_app_id=app.id,
                scope_env=req_env,
                scope_user_id=user.id if req_scope == "user" else None,
                created_by=user.name,
                is_admin=user_is_admin,
            )
        except (VaultPermissionError, VaultError) as exc:
            return {"error": str(exc)}, flags
        record_audit(
            session,
            user.id,
            "vault.create",
            row.slug,
            {"source": "config_copilot", "app": app.number, "scope": row.scope, "scope_env": row.scope_env},
        )
        session.commit()
        flags["vault_changed"] = True
        return {"stored_secret": vault_secret_view(row)}, flags

    cfg = copy.deepcopy(app.config or {})
    if "environments" not in cfg:
        cfg["environments"] = get_app_environments(cfg)
    for e in cfg["environments"]:
        ename = e.get("name")
        if ename:
            cfg.setdefault(ename, {"assignment_group": "", "service": "", "offering": "", "dynatrace_entity": ""})
            cfg[ename].setdefault("connections", [])
    cfg.setdefault("skills", [])
    cfg.setdefault("tools", [])

    if tool_name == "create_environment":
        ename = str(args.get("name") or "").strip()
        if not ename:
            return {"error": "Environment name is required."}, flags
        existing_envs = get_app_environments(cfg)
        if any(e["name"].lower() == ename.lower() for e in existing_envs):
            return {"error": f"Environment '{ename}' already exists on {app.name}."}, flags
        if len(existing_envs) >= len(ENV_COLOR_PALETTE):
            return {"error": f"Maximum of {len(ENV_COLOR_PALETTE)} environments reached."}, flags
        req_color = str(args.get("color") or "").strip().lower()
        used_colors = {e["color"].lower() for e in existing_envs}
        if req_color and req_color in used_colors:
            return {"error": f"Color '{req_color}' is already used by another environment. Pick a unique color."}, flags
        chosen_color = pick_next_unique_color(existing_envs, req_color)
        new_meta = {"id": f"env-{uuid.uuid4().hex[:6]}", "name": ename, "color": chosen_color}
        existing_envs.append(new_meta)
        cfg["environments"] = existing_envs
        defaults = cfg.get("cmdb_defaults") if isinstance(cfg.get("cmdb_defaults"), dict) else {}
        copy_defaults = args.get("copy_cmdb_defaults", True)
        cfg[ename] = {
            "assignment_group": str(defaults.get("assignment_group") or "") if copy_defaults else "",
            "service": str(defaults.get("service") or "") if copy_defaults else "",
            "offering": str(defaults.get("offering") or "") if copy_defaults else "",
            "dynatrace_entity": str(defaults.get("dynatrace_entity") or "") if copy_defaults else "",
            "connections": [],
        }
        summary: dict[str, Any] = {"created_environment": new_meta}
        flags["app_changed"] = True

    elif tool_name == "configure_servicenow":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        for field in ("assignment_group", "service", "offering"):
            if field in args and args[field] is not None:
                cfg[env][field] = str(args[field]).strip()
        summary = {"updated": "ServiceNow", "environment": env, "config": cfg[env]}
        flags["app_changed"] = True

    elif tool_name == "configure_dynatrace":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        cfg[env]["dynatrace_entity"] = str(args.get("dynatrace_entity", "")).strip()
        summary = {"updated": "Dynatrace", "environment": env, "dynatrace_entity": cfg[env]["dynatrace_entity"]}
        flags["app_changed"] = True

    elif tool_name == "add_db_connection":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        name = str(args.get("name") or "").strip()
        db_type = str(args.get("db_type") or "postgresql").strip().lower()
        if not name:
            return {"error": "Database connection name is required."}, flags
        engine_meta = DB_ENGINE_BY_ID.get(db_type)
        if not engine_meta:
            return {"error": f"Unknown db_type '{db_type}'. Choose from: {', '.join(sorted(DB_ENGINE_BY_ID))}"}, flags

        # Auto-encrypt inline password into the env-scoped Credential Vault so plaintext NEVER touches app.config
        vault_id: int | None = None
        vault_slug = str(args.get("vault_secret_slug") or "").strip()
        raw_pw = str(args.get("password") or "").strip()
        if raw_pw:
            try:
                sec = create_vault_secret(
                    session,
                    name=f"{app.name} — {name} ({env}) Password",
                    value=raw_pw,
                    secret_type="password",
                    description=f"Auto-encrypted {engine_meta['name']} credential for {app.name} ({env})",
                    scope="app",
                    scope_team_id=app.team_id,
                    scope_app_id=app.id,
                    scope_env=env,
                    slug=vault_slug or None,
                    created_by=user.name,
                    is_admin=user_is_admin,
                )
                vault_id = sec.id
                vault_slug = sec.slug
                flags["vault_changed"] = True
            except VaultError as exc:
                return {"error": str(exc)}, flags
        elif vault_slug:
            existing_sec = _find_vault_by_ref(session, vault_slug)
            if existing_sec:
                vault_id = existing_sec.id
                vault_slug = existing_sec.slug

        host = str(args.get("host") or "").strip()
        port = str(args.get("port") or engine_meta.get("default_port") or "").strip()
        database = str(args.get("database") or "").strip()
        username = str(args.get("username") or "").strip()
        schema_name = str(args.get("schema") or ("public" if db_type == "postgresql" else "")).strip()
        ssl_mode = str(args.get("ssl_mode") or "prefer").strip()

        endpoint_summary = f"{host}:{port}/{database}" if host and port else (f"{host}/{database}" if host else database)
        conns = [c for c in cfg[env]["connections"] if c.get("name", "").lower() != name.lower()]
        item: dict[str, Any] = {
            "id": f"db-{uuid.uuid4().hex[:8]}",
            "category": "database",
            "name": name,
            "type": engine_meta["name"],
            "db_type": db_type,
            "dialect": engine_meta["dialect"],
            "host": host,
            "port": port,
            "database": database,
            "username": username,
            "schema": schema_name,
            "ssl_mode": ssl_mode,
            "vault_secret_id": vault_id,
            "vault_secret_slug": vault_slug,
            "endpoint": endpoint_summary,
            "detail": str(args.get("detail") or f"{engine_meta['name']} ({engine_meta['dialect']})").strip(),
        }
        conns.append(item)
        cfg[env]["connections"] = conns
        summary = {"added_db_connection": item, "environment": env, "vault_encrypted": bool(vault_slug)}
        flags["app_changed"] = True

    elif tool_name == "add_nas_connection":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        name = str(args.get("name") or "").strip()
        protocol = str(args.get("protocol") or "SMB").strip()
        if not name:
            return {"error": "NAS / Storage connection name is required."}, flags

        vault_id = None
        vault_slug = str(args.get("vault_secret_slug") or "").strip()
        raw_pw = str(args.get("password") or "").strip()
        if raw_pw:
            try:
                sec = create_vault_secret(
                    session,
                    name=f"{app.name} — {name} ({env}) Secret",
                    value=raw_pw,
                    secret_type="password",
                    description=f"Auto-encrypted {protocol} storage credential for {app.name} ({env})",
                    scope="app",
                    scope_team_id=app.team_id,
                    scope_app_id=app.id,
                    scope_env=env,
                    slug=vault_slug or None,
                    created_by=user.name,
                    is_admin=user_is_admin,
                )
                vault_id = sec.id
                vault_slug = sec.slug
                flags["vault_changed"] = True
            except VaultError as exc:
                return {"error": str(exc)}, flags
        elif vault_slug:
            existing_sec = _find_vault_by_ref(session, vault_slug)
            if existing_sec:
                vault_id = existing_sec.id
                vault_slug = existing_sec.slug

        host = str(args.get("host") or "").strip()
        mount_path = str(args.get("mount_path") or "").strip()
        username = str(args.get("username") or "").strip()
        endpoint_summary = f"{host}{mount_path}" if (host and mount_path.startswith("/")) else (f"{host}/{mount_path}" if host and mount_path else (mount_path or host))
        conns = [c for c in cfg[env]["connections"] if c.get("name", "").lower() != name.lower()]
        item = {
            "id": f"nas-{uuid.uuid4().hex[:8]}",
            "category": "nas",
            "name": name,
            "type": protocol,
            "protocol": protocol,
            "host": host,
            "mount_path": mount_path,
            "username": username,
            "vault_secret_id": vault_id,
            "vault_secret_slug": vault_slug,
            "endpoint": endpoint_summary,
            "detail": str(args.get("detail") or f"{protocol} File Share / Storage").strip(),
        }
        conns.append(item)
        cfg[env]["connections"] = conns
        summary = {"added_nas_connection": item, "environment": env, "vault_encrypted": bool(vault_slug)}
        flags["app_changed"] = True

    elif tool_name == "create_python_connector":
        try:
            conn_row = create_custom_connector(
                session,
                name=str(args.get("name") or ""),
                code=str(args.get("code") or ""),
                category=str(args.get("category") or "custom"),
                description=str(args.get("description") or ""),
                scope=str(args.get("scope") or "global"),
                scope_team_id=app.team_id,
                scope_app_id=app.id,
                config_schema=args.get("config_schema") if isinstance(args.get("config_schema"), list) else [],
                secret_keys=args.get("secret_keys") if isinstance(args.get("secret_keys"), list) else [],
                created_by=user.name,
            )
        except ConnectorError as exc:
            return {"error": str(exc)}, flags

        flags["connectors_changed"] = True
        summary = {"created_custom_connector": connector_view(conn_row)}

        attach_raw = str(args.get("attach_to_environment") or default_env or "").strip()
        if attach_raw and attach_raw.lower() != "none":
            attach_env = _ensure_env_bucket(cfg, attach_raw)
            inst_name = str(args.get("instance_name") or conn_row.name).strip()
            inst_cfg = args.get("instance_config") if isinstance(args.get("instance_config"), dict) else {}
            v_bind = args.get("vault_bindings") if isinstance(args.get("vault_bindings"), dict) else {}
            conns = [c for c in cfg[attach_env]["connections"] if c.get("name", "").lower() != inst_name.lower()]
            node_item = {
                "id": f"pyconn-{uuid.uuid4().hex[:8]}",
                "category": "python_connector",
                "name": inst_name,
                "type": f"Custom · {conn_row.category}",
                "connector_id": conn_row.id,
                "connector_slug": conn_row.slug,
                "instance_config": inst_cfg,
                "vault_bindings": v_bind,
                "endpoint": str(inst_cfg.get("base_url") or inst_cfg.get("host") or f"connector://{conn_row.slug}"),
                "detail": conn_row.description[:140],
            }
            conns.append(node_item)
            cfg[attach_env]["connections"] = conns
            summary["attached_node"] = node_item
            summary["environment"] = attach_env
            flags["app_changed"] = True

    elif tool_name == "attach_reusable_connector":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        cslug = str(args.get("connector_slug") or "").strip()
        conn_row = session.exec(select(CustomConnector).where(CustomConnector.slug == cslug)).first()
        if not conn_row:
            return {"error": f"Reusable Custom Connector '{cslug}' not found. Call list_reusable_connectors first."}, flags
        inst_name = str(args.get("instance_name") or conn_row.name).strip()
        inst_cfg = args.get("instance_config") if isinstance(args.get("instance_config"), dict) else {}
        v_bind = args.get("vault_bindings") if isinstance(args.get("vault_bindings"), dict) else {}
        conns = [c for c in cfg[env]["connections"] if c.get("name", "").lower() != inst_name.lower()]
        node_item = {
            "id": f"pyconn-{uuid.uuid4().hex[:8]}",
            "category": "python_connector",
            "name": inst_name,
            "type": f"Custom · {conn_row.category}",
            "connector_id": conn_row.id,
            "connector_slug": conn_row.slug,
            "instance_config": inst_cfg,
            "vault_bindings": v_bind,
            "endpoint": str(inst_cfg.get("base_url") or inst_cfg.get("host") or f"connector://{conn_row.slug}"),
            "detail": str(args.get("detail") or conn_row.description)[:140],
        }
        conns.append(node_item)
        cfg[env]["connections"] = conns
        summary = {"attached_reusable_connector": node_item, "environment": env}
        flags["app_changed"] = True

    elif tool_name == "configure_app_agents":
        valid_slugs = {a.slug for a in session.exec(select(AgentDefinition)).all() if a.enabled}
        current = list(cfg.get("enabled_agents")) if isinstance(cfg.get("enabled_agents"), list) else sorted(valid_slugs)
        if isinstance(args.get("enabled_agents"), list):
            next_list = [s for s in args["enabled_agents"] if isinstance(s, str) and s in valid_slugs]
        else:
            next_set = set(current)
            for s in (args.get("add_agents") or []):
                if isinstance(s, str) and s in valid_slugs:
                    next_set.add(s)
            for s in (args.get("remove_agents") or []):
                next_set.discard(s)
            next_list = sorted(next_set)
        if "prime" in valid_slugs and "prime" not in next_list:
            next_list.insert(0, "prime")
        cfg["enabled_agents"] = next_list
        summary = {"enabled_agents": next_list, "count": len(next_list)}
        flags["app_changed"] = True

    elif tool_name == "add_connection":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        name = str(args.get("name", "")).strip()
        ctype = str(args.get("type", "Integration")).strip()
        if not name:
            return {"error": "Connection name is required."}, flags
        vault_slug = str(args.get("vault_secret_slug") or "").strip()
        sec = _find_vault_by_ref(session, vault_slug) if vault_slug else None
        conns = [c for c in cfg[env]["connections"] if c.get("name", "").lower() != name.lower()]
        item = {
            "id": f"conn-{uuid.uuid4().hex[:8]}",
            "category": "integration",
            "name": name,
            "type": ctype,
            "endpoint": str(args.get("endpoint", "")).strip(),
            "detail": str(args.get("detail", "")).strip(),
            **({"vault_secret_id": sec.id, "vault_secret_slug": sec.slug} if sec else {}),
        }
        conns.append(item)
        cfg[env]["connections"] = conns
        summary = {"added_connection": item, "environment": env}
        flags["app_changed"] = True

    elif tool_name == "remove_connection":
        env = _ensure_env_bucket(cfg, str(args.get("environment") or default_env))
        target = str(args.get("name", "")).strip().lower()
        before = len(cfg[env]["connections"])
        cfg[env]["connections"] = [c for c in cfg[env]["connections"] if c.get("name", "").lower() != target]
        summary = {"removed": before - len(cfg[env]["connections"]), "environment": env, "name": args.get("name")}
        flags["app_changed"] = True

    elif tool_name == "add_app_skill":
        name = str(args.get("name", "")).strip()
        if not name:
            return {"error": "Skill name is required."}, flags
        skills = [s for s in cfg["skills"] if s.get("name", "").lower() != name.lower()]
        item = {
            "id": f"skill-{uuid.uuid4().hex[:8]}",
            "name": name,
            "description": str(args.get("description", "")).strip(),
            "content": str(args.get("content", "")).strip(),
        }
        skills.append(item)
        cfg["skills"] = skills
        summary = {"added_skill": item}
        flags["app_changed"] = True

    elif tool_name == "add_custom_tool":
        name = _slug_tool(str(args.get("name", "")))
        kind = args.get("kind") if args.get("kind") in ("read", "write") else "read"
        tools = [t for t in cfg["tools"] if t.get("name", "").lower() != name.lower()]
        item = {
            "id": f"tool-{uuid.uuid4().hex[:8]}",
            "name": name,
            "description": str(args.get("description", "")).strip() or f"Custom tool {name}",
            "source": str(args.get("source", "Custom")).strip(),
            "kind": kind,
            "endpoint": str(args.get("endpoint", "")).strip(),
        }
        tools.append(item)
        cfg["tools"] = tools
        summary = {"added_tool": item}
        flags["app_changed"] = True
    else:
        return {"error": f"Unknown configuration tool '{tool_name}'."}, flags

    if flags["app_changed"]:
        app.config = cfg
        app.updated_at = utcnow()
        session.add(app)
        record_audit(session, user.id, f"config.{tool_name}", f"{app.number} ({app.name})", summary)
        session.commit()
        session.refresh(app)
    return summary, flags


async def stream_config_copilot(
    session: Session,
    app: TeamApplication,
    user: User,
    prompt: str,
    environment: str = "Production",
    model_ref: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> AsyncIterator[str]:
    registry = get_provider_registry()
    resolved_model = model_ref or registry.default_model

    vault_items = list_vault_secrets(
        session,
        team_id=app.team_id,
        app_id=app.id,
        env=environment or None,
        user_id=user.id,
    )
    reusable_items = list_custom_connectors(session, team_id=app.team_id, app_id=app.id)
    avail_agents = [a for a in session.exec(select(AgentDefinition)).all() if a.enabled]
    vault_summary = ", ".join(f"{v['slug']} ({v['scope']}{'/' + v['scope_env'] if v.get('scope_env') else ''})" for v in vault_items[:12]) or "none yet"
    reusable_summary = ", ".join(f"{c['slug']} ({c['category']})" for c in reusable_items[:12]) or "none yet"
    agents_summary = ", ".join(f"{a.slug} ({'in-built' if a.kind != 'custom' else 'custom'})" for a in avail_agents[:16]) or "prime"

    system_prompt = (
        "You are Prime's Application Configuration Copilot inside Optimus (Pfizer Digital).\n"
        f"You are configuring application: {app.name} ({app.number}, type: {app.kind}).\n"
        f"Currently selected canvas environment: {environment or 'none yet (create an environment first)'}.\n"
        f"Signed-in user admin privilege for Global Vault scope: {'YES (Admin)' if is_admin_user(user) else 'NO (App/Team/User Vault only)'}.\n"
        f"Available Credential Vault secrets for this env: {vault_summary}\n"
        f"Available Reusable Custom Connectors: {reusable_summary}\n"
        f"Available Agents (in-built & custom): {agents_summary}\n"
        f"Current configuration JSON:\n{json.dumps(app.config, indent=2)}\n\n"
        "YOUR JOB:\n"
        "- Create color-coded environments (`create_environment`), add Database Connectors (`add_db_connection`), "
        "add NAS / File Share / Object Storage connectors (`add_nas_connection`), store encrypted env-scoped credentials in Vault (`store_vault_secret`), "
        "author reusable Custom Connectors (`create_python_connector`), attach existing Custom Connectors (`attach_reusable_connector`), "
        "activate/deactivate Agents (`configure_app_agents`), update ServiceNow/Dynatrace, or add Integrations, App Skills, and Custom Tools.\n"
        "- SECURITY RULE: Never store plaintext passwords in config fields. Always bind `vault_secret_slug` or pass `password` (auto-encrypted into the active environment Vault). Only Admins can create Global Vault secrets.\n"
        "- Always invoke the appropriate tool(s) immediately so the ReactFlow canvas updates live.\n"
        "- Keep responses concise, structured, and emoji-free."
    )

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for h in (history or [])[-8:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": prompt.strip()})

    yield sse("start", {"model": resolved_model, "app_id": app.id})

    for _ in range(6):
        assistant_text = ""
        requested_calls: list[dict[str, Any]] = []
        try:
            async for ev in registry.stream_chat(resolved_model, messages, tools=CONFIG_TOOLS):
                if ev["type"] == "token":
                    assistant_text += ev["text"]
                    yield sse("token", {"text": ev["text"]})
                elif ev["type"] == "tool_calls":
                    requested_calls = ev["calls"]
        except ProviderError as exc:
            yield sse("error", {"message": str(exc)})
            return

        if not requested_calls:
            yield sse("done", {"app": _serialize_app(app), "model": resolved_model})
            return

        messages.append({"role": "assistant", "content": assistant_text, "tool_calls": requested_calls})

        for call in requested_calls:
            fn = call.get("function") or {}
            tool_name = fn.get("name", "")
            raw_args = fn.get("arguments", "")
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                args = {}

            # Never stream raw secret values back to the browser in tool_start arguments
            safe_args = {k: ("••••" if k in ("value", "password") else v) for k, v in args.items()}
            yield sse("tool_start", {"id": call["id"], "tool": tool_name, "arguments": safe_args})
            result, flags = _apply_config_tool(session, app, user, tool_name, args, default_env=environment)
            status = "error" if "error" in result else "ok"
            yield sse("tool_result", {"id": call["id"], "tool": tool_name, "status": status, "result": result})
            if flags["app_changed"]:
                yield sse("app_updated", {"app": _serialize_app(app)})
            if flags["vault_changed"]:
                yield sse(
                    "vault_updated",
                    {
                        "count": len(
                            list_vault_secrets(
                                session,
                                team_id=app.team_id,
                                app_id=app.id,
                                env=environment or None,
                                user_id=user.id,
                            )
                        )
                    },
                )
            if flags["connectors_changed"]:
                yield sse("connectors_updated", {"count": len(list_custom_connectors(session, team_id=app.team_id, app_id=app.id))})
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "name": tool_name,
                "content": json.dumps(result, default=str),
            })

    yield sse("done", {"app": _serialize_app(app), "model": resolved_model})
