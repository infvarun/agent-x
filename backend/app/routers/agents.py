"""Admin CRUD API for Inbuilt and Custom-Built Agents (tools, skills, default model, prompts)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session, select

from ..auth import get_current_user, record_audit, require_admin
from ..db import get_session
from ..harness.agents import (
    INBUILT_BY_SLUG,
    SKILL_CATALOG,
    agent_view,
    list_agents_for_context,
    reset_inbuilt_agent,
)
from ..harness.skill_store import list_enabled_skill_packages
from ..harness.tools import tool_catalog
from ..models import AgentDefinition, User, utcnow

router = APIRouter(prefix="/api/agents", tags=["agents"])


class CreateAgentRequest(BaseModel):
    name: str
    slug: str | None = None
    role: str = "Custom Specialist Agent"
    description: str = ""
    icon: str = "sparkle"
    enabled: bool = True
    default_model: str = ""
    system_prompt: str = ""
    tools: list[str] = []
    skills: list[str] = []
    scope_team_id: int | None = None
    scope_app_id: int | None = None


class UpdateAgentRequest(BaseModel):
    name: str | None = None
    role: str | None = None
    description: str | None = None
    icon: str | None = None
    enabled: bool | None = None
    default_model: str | None = None
    system_prompt: str | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return slug[:48] or "custom-agent"


@router.get("/catalog")
def get_agent_catalog(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    merged_skills = list(SKILL_CATALOG)
    existing_ids = {s["id"] for s in merged_skills}
    for pkg in list_enabled_skill_packages(session):
        if pkg["slug"] not in existing_ids:
            merged_skills.append({
                "id": pkg["slug"],
                "name": f"{pkg['display_name']} (Package · {pkg['file_count']} files)",
                "description": pkg["description"],
            })
            existing_ids.add(pkg["slug"])
    return {
        "tools": tool_catalog(),
        "skills": merged_skills,
    }


@router.get("")
def list_agents(
    team_id: int | None = Query(default=None),
    app_id: int | None = Query(default=None),
    include_disabled: bool = Query(default=False),
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = list_agents_for_context(
        session,
        team_id=team_id,
        app_id=app_id,
        include_disabled=include_disabled,
    )
    return [agent_view(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_agent(
    body: CreateAgentRequest,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Agent name is required")
    base_slug = _slugify(body.slug or name)
    slug = base_slug
    suffix = 2
    while session.exec(select(AgentDefinition).where(AgentDefinition.slug == slug)).first():
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    row = AgentDefinition(
        slug=slug,
        name=name,
        role=body.role.strip() or "Custom Specialist Agent",
        description=body.description.strip() or f"Custom specialist agent: {name}",
        icon=body.icon.strip() or "sparkle",
        kind="custom",
        enabled=body.enabled,
        default_model=body.default_model.strip(),
        system_prompt=body.system_prompt.strip()
        or f"You are {name}, a Pfizer Digital specialist agent. Provide concise, evidence-backed enterprise answers without emojis.",
        tools=list(dict.fromkeys(body.tools)),
        skills=list(dict.fromkeys(body.skills)),
        scope_team_id=body.scope_team_id,
        scope_app_id=body.scope_app_id,
    )
    session.add(row)
    record_audit(session, user.id, "agent.create", slug, {"name": name, "tools": row.tools, "default_model": row.default_model})
    session.commit()
    session.refresh(row)
    return agent_view(row)


@router.patch("/{agent_id}")
def update_agent(
    agent_id: int,
    body: UpdateAgentRequest,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    if body.name is not None and body.name.strip():
        row.name = body.name.strip()
    if body.role is not None:
        row.role = body.role.strip()
    if body.description is not None:
        row.description = body.description.strip()
    if body.icon is not None and body.icon.strip():
        row.icon = body.icon.strip()
    if body.enabled is not None:
        if row.slug == "prime" and not body.enabled:
            raise HTTPException(status_code=400, detail="Prime orchestrator cannot be disabled")
        row.enabled = body.enabled
    if body.default_model is not None:
        row.default_model = body.default_model.strip()
    if body.system_prompt is not None:
        row.system_prompt = body.system_prompt.strip()
    if body.tools is not None:
        row.tools = list(dict.fromkeys(body.tools))
    if body.skills is not None:
        row.skills = list(dict.fromkeys(body.skills))
    row.updated_at = utcnow()
    session.add(row)
    record_audit(
        session,
        user.id,
        "agent.update",
        row.slug,
        {"enabled": row.enabled, "default_model": row.default_model, "tools_count": len(row.tools)},
    )
    session.commit()
    session.refresh(row)
    return agent_view(row)


@router.post("/{agent_id}/reset")
def reset_agent(
    agent_id: int,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    if row.slug not in INBUILT_BY_SLUG:
        raise HTTPException(status_code=400, detail="Only inbuilt agents can be reset")
    updated = reset_inbuilt_agent(session, row)
    record_audit(session, user.id, "agent.reset", updated.slug)
    session.commit()
    return agent_view(updated)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(
    agent_id: int,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> None:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    if row.slug in INBUILT_BY_SLUG:
        raise HTTPException(status_code=400, detail="Inbuilt agents cannot be deleted (disable them instead)")
    slug = row.slug
    session.delete(row)
    record_audit(session, user.id, "agent.delete", slug)
    session.commit()
