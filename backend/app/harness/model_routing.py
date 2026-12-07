"""Admin-configurable capability-based model routing (PDF, Dashboard/Infographics, Vision, Code/SQL).

Persisted in PostgreSQL `systemsetting` (`key="model_routing"`). When Admin assigns a
specific model to a capability slot (e.g. Gemini 2.5 Pro for PDFs, Claude Sonnet 4.5 for
Infographic Dashboards, Qwen 2.5 Coder for Python/SQL), Prime automatically routes matching
turns to that model while transparently falling back to the platform default if that provider
is disabled. Regular user UI never displays raw model IDs.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlmodel import Session

from ..models import SystemSetting, utcnow

ROUTING_SETTING_KEY = "model_routing"

ROUTING_SLOTS: list[dict[str, Any]] = [
    {
        "key": "pdf_model",
        "label": "PDF & Document Intelligence",
        "description": "Automatically used when a user uploads a PDF report, SOP, or clinical summary.",
        "recommended_cloud": "Gemini 2.5 Pro / Gemini 2.5 Flash (best native multimodal PDF parsing) or Claude Sonnet 4.5",
        "recommended_local": "ollama/qwen3:8b (paired with built-in deterministic PDF parser)",
    },
    {
        "key": "dashboard_model",
        "label": "Animated Presentations, Dashboards & Infographics",
        "description": "Automatically used when generating bespoke animated HTML presentations (PPT/decks), dashboards, playgrounds, and infographics.",
        "recommended_cloud": "GPT-6.2 Astra (richest custom HTML/SVG/GSAP motion design) or Claude Sonnet 4.5",
        "recommended_local": "ollama/qwen3:8b",
    },
    {
        "key": "vision_model",
        "label": "Screenshots & Image Vision",
        "description": "Automatically used when a user pastes or uploads screenshots or architecture diagrams.",
        "recommended_cloud": "Gemini 2.5 Flash / GPT-4o / Claude Sonnet 4.5",
        "recommended_local": "ollama/gemma3:4b or ollama/muse-glimmer:latest",
    },
    {
        "key": "code_model",
        "label": "Python Sandbox & SQL Analytics",
        "description": "Automatically used for Python data scripts, DQL, and complex multi-dialect SQL queries.",
        "recommended_cloud": "Claude Sonnet 4.5 or GPT-4.1",
        "recommended_local": "ollama/qwen2.5-coder:7b",
    },
]

VALID_ROUTE_KEYS = {s["key"] for s in ROUTING_SLOTS}

_DASHBOARD_RE = re.compile(
    r"(?:/(?:presentation|dashboard|playground|visualize)\b|\b(?:dashboard|infographic|infographics|presentation|slide\s+deck|slides|ppt|pptx|deck|animated|motion\s+graphic|gsap|visuali[sz]\w*|line\s+graph|bar\s+chart|area\s+chart|donut\s+chart|table\s+filter|html\s+report|kpi\s+card|dark\s+mode)\b)",
    re.I,
)
_CODE_RE = re.compile(
    r"\b(python|script|sql|mssql|oracle|postgres|snowflake|mysql|cte|window function|dql|query|pandas|openpyxl)\b",
    re.I,
)


def get_routing_map(session: Session) -> dict[str, str]:
    row = session.get(SystemSetting, ROUTING_SETTING_KEY)
    base = {k: "" for k in VALID_ROUTE_KEYS}
    if not row or not row.value:
        return base
    try:
        parsed = json.loads(row.value)
        if isinstance(parsed, dict):
            for k in VALID_ROUTE_KEYS:
                val = parsed.get(k)
                if isinstance(val, str):
                    base[k] = val.strip()
    except json.JSONDecodeError:
        pass
    return base


def get_model_routing_payload(session: Session, default_model: str = "") -> dict[str, Any]:
    routes = get_routing_map(session)
    return {
        "default_model": default_model,
        "routes": routes,
        "slots": [
            {
                **slot,
                "model": routes.get(slot["key"], ""),
            }
            for slot in ROUTING_SLOTS
        ],
    }


def update_model_routing(session: Session, patch: dict[str, str], default_model: str = "") -> dict[str, Any]:
    current = get_routing_map(session)
    for k, v in patch.items():
        if k in VALID_ROUTE_KEYS:
            current[k] = str(v or "").strip()
    row = session.get(SystemSetting, ROUTING_SETTING_KEY)
    encoded = json.dumps(current)
    if row:
        row.value = encoded
        row.updated_at = utcnow()
    else:
        row = SystemSetting(key=ROUTING_SETTING_KEY, value=encoded)
    session.add(row)
    session.commit()
    return get_model_routing_payload(session, default_model=default_model)


def resolve_task_model(
    session: Session,
    *,
    agent_default_model: str | None,
    requested_model: str | None,
    fallback_default: str,
    prompt_text: str,
    attachments: list[dict[str, Any]] | None = None,
    has_active_dashboard: bool = False,
    enabled_provider_ids: set[str] | None = None,
) -> tuple[str, str]:
    """Select the optimal model based on Admin routing rules with safe fallback.

    Returns ``(resolved_model_ref, route_slot)``.
    """
    if agent_default_model and agent_default_model.strip():
        return agent_default_model.strip(), "agent_override"

    routes = get_routing_map(session)
    atts = attachments or []
    has_pdf = any(
        str(a.get("filename") or "").lower().endswith(".pdf")
        or str(a.get("mime_type") or "").lower() == "application/pdf"
        for a in atts
    )
    has_image = any(
        bool(a.get("is_image")) or str(a.get("mime_type") or "").lower().startswith("image/")
        for a in atts
    )

    def _usable(ref: str) -> bool:
        if not ref or "/" not in ref:
            return False
        if enabled_provider_ids is None:
            return True
        pid = ref.split("/", 1)[0]
        return pid in enabled_provider_ids

    req_clean = (requested_model or "").strip()
    if req_clean.lower() == "auto":
        req_clean = ""

    # Respect an explicit user model selection from the Composer when it differs from the default
    if req_clean and req_clean != fallback_default and _usable(req_clean):
        return req_clean, "user_override"

    candidates: list[tuple[str, str]] = []
    if has_pdf:
        candidates.append(("pdf_model", routes.get("pdf_model", "")))
    if has_image:
        candidates.append(("vision_model", routes.get("vision_model", "")))
    if has_active_dashboard or _DASHBOARD_RE.search(prompt_text or ""):
        candidates.append(("dashboard_model", routes.get("dashboard_model", "")))
    if _CODE_RE.search(prompt_text or ""):
        candidates.append(("code_model", routes.get("code_model", "")))

    for slot_key, candidate_ref in candidates:
        if _usable(candidate_ref):
            return candidate_ref, slot_key

    base = req_clean or fallback_default
    if _usable(base):
        return base, "default"
    return fallback_default, "default"
