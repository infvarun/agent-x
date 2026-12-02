"""Platform-wide Feature Controls managed by Super User Admins (`systemsetting.feature_flags`)."""

from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session

from ..models import SystemSetting, utcnow

FEATURE_CATALOG: list[dict[str, Any]] = [
    {
        "key": "db_connectors",
        "label": "Multi-Database Connectors & Live Schema Explorer",
        "description": "Allow App Managers to wire PostgreSQL, MySQL, MSSQL, Oracle, Snowflake, and 24+ database engines.",
        "category": "Connectors",
        "default": True,
    },
    {
        "key": "custom_connectors",
        "label": "Reusable Custom Connectors (Python Sandbox)",
        "description": "Allow authoring and attaching AST-validated reusable custom connectors across apps.",
        "category": "Connectors",
        "default": True,
    },
    {
        "key": "vault_secrets",
        "label": "Encrypted Credential Vault",
        "description": "Enable Fernet AES-128-CBC + HMAC encrypted credential storage scoped by User, App/Env, Team, or Global.",
        "category": "Security",
        "default": True,
    },
    {
        "key": "config_copilot",
        "label": "App Configuration Copilot",
        "description": "Enable embedded Prime Config Copilot inside the ReactFlow App Config Studio.",
        "category": "AI & Agents",
        "default": True,
    },
    {
        "key": "browser_use",
        "label": "Browser Automation Tool",
        "description": "Allow workspace agents to navigate web apps and capture live diagnostic screenshots.",
        "category": "AI & Agents",
        "default": True,
    },
    {
        "key": "python_sandbox",
        "label": "Approval-Gated Python Diagnostics Sandbox",
        "description": "Allow agents to propose approval-gated Python diagnostic scripts in Command Center.",
        "category": "AI & Agents",
        "default": True,
    },
    {
        "key": "skill_generator",
        "label": "Multi-File Skill Generator Studio",
        "description": "Allow generating and editing SKILL.md multi-file packages from PDFs, code, or docs.",
        "category": "AI & Agents",
        "default": True,
    },
    {
        "key": "self_service_team_creation",
        "label": "Self-Service Team Creation & Join Requests",
        "description": "Allow any Pfizer SSO user to request creating or joining a team (subject to Site Manager / Admin approval).",
        "category": "Governance",
        "default": True,
    },
    {
        "key": "first_comer_dashboard_studio",
        "label": "First-Comer Interactive HTML Dashboard Studio",
        "description": "Allow unassigned SSO users to upload CSV/XLSX/PDF files and generate Playwright-verified single-file animated HTML dashboards.",
        "category": "Day-0 Sandbox",
        "default": True,
    },
    {
        "key": "first_comer_code_sandbox",
        "label": "First-Comer Isolated Python Data Sandbox",
        "description": "Allow unassigned SSO users to run AST-validated, network-blocked, session-jailed Python analytics scripts (zero DB/server access).",
        "category": "Day-0 Sandbox",
        "default": True,
    },
]

_SETTING_KEY = "feature_flags"


def get_feature_flags(session: Session) -> dict[str, bool]:
    flags = {item["key"]: bool(item["default"]) for item in FEATURE_CATALOG}
    row = session.get(SystemSetting, _SETTING_KEY)
    if row and row.value:
        try:
            saved = json.loads(row.value)
            if isinstance(saved, dict):
                for k, v in saved.items():
                    if k in flags:
                        flags[k] = bool(v)
        except json.JSONDecodeError:
            pass
    return flags


def is_feature_enabled(session: Session, key: str) -> bool:
    return bool(get_feature_flags(session).get(key, True))


def get_feature_list(session: Session) -> list[dict[str, Any]]:
    flags = get_feature_flags(session)
    return [
        {
            "key": item["key"],
            "label": item["label"],
            "description": item["description"],
            "category": item["category"],
            "enabled": flags[item["key"]],
        }
        for item in FEATURE_CATALOG
    ]


def update_feature_flags(session: Session, updates: dict[str, bool]) -> list[dict[str, Any]]:
    flags = get_feature_flags(session)
    for k, v in updates.items():
        if k in flags:
            flags[k] = bool(v)
    row = session.get(SystemSetting, _SETTING_KEY)
    if row:
        row.value = json.dumps(flags)
        row.updated_at = utcnow()
    else:
        row = SystemSetting(key=_SETTING_KEY, value=json.dumps(flags))
    session.add(row)
    session.commit()
    return get_feature_list(session)
