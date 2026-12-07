"""Skills Studio API: multi-file Skill Browser, File Editor, PDF/code Skill Generator, and ZIP import/export."""

from __future__ import annotations

import json
import shutil
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..auth import get_current_user, is_admin_user, record_audit, user_has_approved_team
from ..db import get_session
from ..harness.curated_skills_pack import list_slash_commands
from ..harness.skill_store import (
    SKILLS_ROOT,
    delete_skill_file,
    export_skill_zip,
    generate_skill_package,
    import_skill_zip,
    optimize_skill_description,
    skill_detail_view,
    skill_summary_view,
    upsert_skill_file,
    validate_skill_package,
)
from ..models import AppManager, SkillFile, SkillPackage, TeamMember, User, utcnow

router = APIRouter(prefix="/api/skills", tags=["skills"])


def _require_skill_write(session: Session, user: User, scope: str) -> None:
    if is_admin_user(user):
        return
    if scope == "global":
        raise HTTPException(
            status_code=403,
            detail="Only Admins can create, modify, or delete Global skills.",
        )
    # Team/app scoped skills require being an approved Team Lead or delegated App Manager
    is_lead = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user.id,
            TeamMember.role == "lead",
            TeamMember.approval_status == "approved",
        )
    ).first()
    if is_lead:
        return
    is_mgr = session.exec(select(AppManager).where(AppManager.user_id == user.id)).first()
    if is_mgr:
        return
    raise HTTPException(
        status_code=403,
        detail="Only Admins, Team Leads, or App Managers can manage team or application skills.",
    )


class UpdateSkillMetaRequest(BaseModel):
    display_name: str | None = None
    description: str | None = None
    compatibility: str | None = None
    license: str | None = None
    scope: str | None = None
    target_agents: list[str] | None = None
    enabled: bool | None = None


class UpsertSkillFileRequest(BaseModel):
    path: str
    content: str


class OptimizeDescriptionRequest(BaseModel):
    model: str | None = None
    use_ai: bool = True
    apply: bool = True


def _parse_agent_list(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return ["prime"]
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()] or ["prime"]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in text.split(",") if part.strip()] or ["prime"]


@router.get("")
def list_skills(
    q: str = Query(default=""),
    scope: str = Query(default=""),
    include_disabled: bool = Query(default=True),
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    stmt = select(SkillPackage).order_by(col(SkillPackage.updated_at).desc())
    if not include_disabled:
        stmt = stmt.where(SkillPackage.enabled == True)  # noqa: E712
    if scope in ("global", "team", "app"):
        stmt = stmt.where(SkillPackage.scope == scope)
    rows = session.exec(stmt).all()
    query = q.strip().lower()
    out: list[dict[str, Any]] = []
    for row in rows:
        if query:
            hay = f"{row.slug} {row.display_name} {row.description} {row.source_summary}".lower()
            if query not in hay:
                continue
        out.append(skill_summary_view(session, row))
    return out


@router.get("/commands")
def list_skill_commands(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return enabled `/` slash commands, documentation metadata, and rotating composer hints."""
    enabled_rows = session.exec(
        select(SkillPackage).where(SkillPackage.enabled == True)  # noqa: E712
    ).all()
    slug_to_id = {row.slug: row.id for row in enabled_rows if row.id is not None}
    is_first_comer = (not user_has_approved_team(session, user)) and (not is_admin_user(user))
    payload = list_slash_commands(set(slug_to_id.keys()), is_first_comer=is_first_comer)
    for item in payload["commands"]:
        item["skill_id"] = slug_to_id.get(item["skill_slug"])
    return payload


@router.get("/{skill_id}")
def get_skill_detail(
    skill_id: int,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    return skill_detail_view(session, skill)


@router.get("/{skill_id}/validate")
def validate_skill_endpoint(
    skill_id: int,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Validate a SkillPackage against the `skill-creator` quick_validate & progressive-disclosure spec."""
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    return validate_skill_package(session, skill)


@router.post("/{skill_id}/optimize-description")
async def optimize_skill_description_endpoint(
    skill_id: int,
    body: OptimizeDescriptionRequest | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Optimize a skill's trigger description and create `evals/trigger-evals.json` using `skill-creator` rules."""
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    _require_skill_write(session, user, skill.scope)
    req = body or OptimizeDescriptionRequest()
    result = await optimize_skill_description(
        session,
        skill,
        model_ref=(req.model or "").strip() or None,
        use_ai=req.use_ai,
        apply=req.apply,
    )
    record_audit(
        session,
        user.id,
        "skill.optimize_description",
        skill.slug,
        {"applied": result["applied"], "used_ai": result["used_ai"]},
    )
    session.commit()
    return result


@router.post("/generate", status_code=status.HTTP_201_CREATED)
async def generate_skill(
    name: str = Form(...),
    description: str = Form(default=""),
    raw_instructions: str = Form(default=""),
    scope: str = Form(default="global"),
    target_agents: str = Form(default="prime"),
    license: str = Form(default="Pfizer Internal"),
    use_ai: bool = Form(default=True),
    model: str = Form(default=""),
    files: list[UploadFile] | None = File(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not name.strip():
        raise HTTPException(status_code=400, detail="Skill name is required")
    clean_scope = scope if scope in ("global", "team", "app") else "global"
    _require_skill_write(session, user, clean_scope)

    uploaded_pairs: list[tuple[str, bytes]] = []
    for up in files or []:
        if not up or not up.filename:
            continue
        raw = await up.read()
        if len(raw) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"File '{up.filename}' exceeds 15 MB limit")
        uploaded_pairs.append((up.filename, raw))

    agents_list = _parse_agent_list(target_agents)
    skill = await generate_skill_package(
        session,
        user,
        name=name.strip(),
        description=description.strip(),
        raw_instructions=raw_instructions,
        uploaded_files=uploaded_pairs,
        scope=scope,
        target_agents=agents_list,
        license_str=license.strip() or "Pfizer Internal",
        use_ai=use_ai,
        model_ref=model.strip() or None,
    )
    record_audit(
        session,
        user.id,
        "skill.generate",
        skill.slug,
        {"display_name": skill.display_name, "sources": [fn for fn, _ in uploaded_pairs], "use_ai": use_ai},
    )
    session.commit()
    return skill_detail_view(session, skill)


@router.post("/import-zip", status_code=status.HTTP_201_CREATED)
async def import_zip_package(
    file: UploadFile = File(...),
    scope: str = Form(default="global"),
    target_agents: str = Form(default="prime"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    clean_scope = scope if scope in ("global", "team", "app") else "global"
    _require_skill_write(session, user, clean_scope)
    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="ZIP archive exceeds 20 MB limit")
    try:
        skill = import_skill_zip(
            session,
            user,
            raw,
            filename=file.filename or "skill.zip",
            scope=scope,
            target_agents=_parse_agent_list(target_agents),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit(session, user.id, "skill.import_zip", skill.slug, {"filename": file.filename})
    session.commit()
    return skill_detail_view(session, skill)


@router.patch("/{skill_id}")
def update_skill_meta(
    skill_id: int,
    body: UpdateSkillMetaRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    _require_skill_write(session, user, skill.scope)
    if body.scope is not None and body.scope in ("global", "team", "app"):
        _require_skill_write(session, user, body.scope)
    if body.display_name is not None and body.display_name.strip():
        skill.display_name = body.display_name.strip()
    if body.description is not None:
        skill.description = body.description.strip()
    if body.compatibility is not None:
        skill.compatibility = body.compatibility.strip()
    if body.license is not None:
        skill.license = body.license.strip()
    if body.scope is not None and body.scope in ("global", "team", "app"):
        skill.scope = body.scope
    if body.target_agents is not None:
        skill.target_agents = list(dict.fromkeys(a.strip() for a in body.target_agents if a.strip()))
    if body.enabled is not None:
        skill.enabled = body.enabled
    skill.updated_at = utcnow()
    session.add(skill)
    record_audit(session, user.id, "skill.update", skill.slug, {"enabled": skill.enabled, "scope": skill.scope})
    session.commit()
    session.refresh(skill)
    return skill_detail_view(session, skill)


@router.put("/{skill_id}/file")
def save_skill_file(
    skill_id: int,
    body: UpsertSkillFileRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    _require_skill_write(session, user, skill.scope)
    try:
        saved = upsert_skill_file(session, skill, body.path, body.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(session, user.id, "skill.file.save", f"{skill.slug}/{saved.path}", {"size_bytes": saved.size_bytes})
    session.commit()
    return skill_detail_view(session, skill)


@router.delete("/{skill_id}/file")
def remove_skill_file(
    skill_id: int,
    path: str = Query(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    _require_skill_write(session, user, skill.scope)
    try:
        delete_skill_file(session, skill, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    record_audit(session, user.id, "skill.file.delete", f"{skill.slug}/{path}")
    session.commit()
    return skill_detail_view(session, skill)


@router.get("/{skill_id}/export")
def download_skill_zip(
    skill_id: int,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    payload = export_skill_zip(session, skill)
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{skill.slug}.zip"'},
    )


@router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_skill_package(
    skill_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    skill = session.get(SkillPackage, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill package not found")
    _require_skill_write(session, user, skill.scope)
    slug = skill.slug
    files = session.exec(select(SkillFile).where(SkillFile.skill_id == skill.id)).all()
    for f in files:
        session.delete(f)
    session.delete(skill)
    record_audit(session, user.id, "skill.delete", slug)
    session.commit()
    disk_dir = SKILLS_ROOT / slug
    if disk_dir.exists():
        shutil.rmtree(disk_dir, ignore_errors=True)
