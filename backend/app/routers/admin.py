"""Super-User Admin Control Center, Feature Controls, User Management & Site Manager Approvals API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session, col, func, select

from ..auth import (
    get_current_user,
    is_admin_user,
    is_site_manager_user,
    record_audit,
    require_admin,
    require_approver,
)
from ..db import get_session
from ..harness.features import get_feature_list, update_feature_flags
from ..harness.guardrails import evaluate_prompt_guardrail, get_guardrails_policy, save_guardrails_policy
from ..harness.model_routing import get_model_routing_payload, update_model_routing
from ..harness.providers import get_provider_registry
from ..harness.session_cleanup import cleanup_expired_session_folders, get_session_cleanup_status
from ..models import (
    AgentDefinition,
    AppManager,
    ApprovalRequest,
    ModelProvider,
    SkillPackage,
    Team,
    TeamApplication,
    TeamMember,
    User,
    iso_utc,
    utcnow,
)

router = APIRouter(prefix="/api", tags=["admin"])


class FeatureUpdateRequest(BaseModel):
    flags: dict[str, bool]


class ModelRoutingUpdateRequest(BaseModel):
    routes: dict[str, str]


class UpdateUserRolesRequest(BaseModel):
    is_admin: bool | None = None
    is_site_manager: bool | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: str  # "approve" | "reject"
    note: str = ""


def _serialize_approval(session: Session, req: ApprovalRequest) -> dict[str, Any]:
    requester = session.get(User, req.requester_user_id)
    decider = session.get(User, req.decided_by_user_id) if req.decided_by_user_id else None
    team = session.get(Team, req.team_id) if req.team_id else None
    app = session.get(TeamApplication, req.team_app_id) if req.team_app_id else None
    agent = session.get(AgentDefinition, req.agent_id) if getattr(req, "agent_id", None) else None
    return {
        "id": req.id,
        "request_type": req.request_type,
        "status": req.status,
        "target_label": req.target_label,
        "team_id": req.team_id,
        "team_app_id": req.team_app_id,
        "agent_id": getattr(req, "agent_id", None),
        "note": req.note,
        "decision_note": req.decision_note,
        "requester": {
            "id": requester.id,
            "name": requester.name,
            "email": requester.email,
            "network_id": requester.network_id,
        }
        if requester
        else None,
        "team": {"id": team.id, "name": team.name, "approval_status": team.approval_status} if team else None,
        "app": {
            "id": app.id,
            "name": app.name,
            "number": app.number,
            "approval_status": app.approval_status,
        }
        if app
        else None,
        "agent": {
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "visibility": agent.visibility,
            "approval_status": agent.approval_status,
        }
        if agent
        else None,
        "decided_by": {"id": decider.id, "name": decider.name, "email": decider.email} if decider else None,
        "created_at": iso_utc(req.created_at),
        "decided_at": iso_utc(req.decided_at),
    }


@router.get("/features")
def list_features(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Return platform feature flags so the UI respects Admin-configured feature toggles."""
    return get_feature_list(session)


@router.patch("/admin/features")
def patch_features(
    body: FeatureUpdateRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    updated = update_feature_flags(session, body.flags)
    record_audit(session, admin.id, "admin.features.update", "feature_flags", body.flags)
    session.commit()
    return updated


@router.get("/admin/model-routing")
def get_admin_model_routing(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return Admin-configurable task/capability model routing (PDF, Dashboard/Infographics, Vision, Code/SQL)."""
    return get_model_routing_payload(session, default_model=get_provider_registry().default_model)


@router.patch("/admin/model-routing")
def patch_admin_model_routing(
    body: ModelRoutingUpdateRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    updated = update_model_routing(
        session,
        body.routes,
        default_model=get_provider_registry().default_model,
    )
    record_audit(session, admin.id, "admin.model_routing.update", "model_routing", updated["routes"])
    session.commit()
    return updated


@router.get("/admin/session-cleanup")
def admin_session_cleanup_status(_: User = Depends(require_admin)) -> dict[str, Any]:
    """Return 48-hour temporary session workspace cleanup schedule and disk stats."""
    return get_session_cleanup_status()


@router.post("/admin/session-cleanup/run")
def admin_run_session_cleanup(
    dry_run: bool = Query(default=False),
    ttl_hours: float | None = Query(default=None),
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Trigger an immediate cleanup pass of expired per-user temporary session folders."""
    res = cleanup_expired_session_folders(ttl_hours=ttl_hours, dry_run=dry_run)
    if not dry_run:
        record_audit(session, admin.id, "admin.session_cleanup.run", "workspace_files", res)
        session.commit()
    return res


@router.get("/admin/overview")
def admin_overview(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    users = session.exec(select(User)).all()
    teams = session.exec(select(Team)).all()
    apps = session.exec(select(TeamApplication)).all()
    agents = session.exec(select(AgentDefinition)).all()
    providers = session.exec(select(ModelProvider)).all()
    skills = session.exec(select(SkillPackage)).all()
    pending_count = session.exec(
        select(func.count()).select_from(ApprovalRequest).where(ApprovalRequest.status == "pending")
    ).one()
    return {
        "total_users": len(users),
        "admin_count": sum(1 for u in users if is_admin_user(u)),
        "site_manager_count": sum(1 for u in users if is_site_manager_user(u)),
        "total_teams": len([t for t in teams if (t.approval_status or "approved") == "approved"]),
        "pending_teams": len([t for t in teams if t.approval_status == "pending"]),
        "total_apps": len([a for a in apps if (a.approval_status or "approved") == "approved"]),
        "pending_apps": len([a for a in apps if a.approval_status == "pending"]),
        "pending_approvals": int(pending_count),
        "enabled_agents": sum(1 for a in agents if a.enabled),
        "total_agents": len(agents),
        "enabled_providers": sum(1 for p in providers if p.enabled),
        "total_skills": len(skills),
        "features": get_feature_list(session),
    }


@router.get("/admin/users")
def admin_list_users(
    _: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Full User Management directory with Admin/Site Manager flags, Team roles, and Per-App App Manager delegations."""
    users = session.exec(select(User).order_by(col(User.name))).all()
    teams_by_id = {t.id: t for t in session.exec(select(Team)).all()}
    apps_by_id = {a.id: a for a in session.exec(select(TeamApplication)).all()}
    memberships = session.exec(select(TeamMember)).all()
    managers = session.exec(select(AppManager)).all()

    mem_by_user: dict[int, list[dict[str, Any]]] = {}
    for m in memberships:
        t = teams_by_id.get(m.team_id)
        if not t or (m.approval_status or "approved") == "rejected":
            continue
        mem_by_user.setdefault(m.user_id, []).append({
            "team_id": t.id,
            "team_name": t.name,
            "role": m.role,
            "approval_status": m.approval_status or "approved",
        })

    mgr_by_user: dict[int, list[dict[str, Any]]] = {}
    for mr in managers:
        a = apps_by_id.get(mr.team_app_id)
        if not a:
            continue
        mgr_by_user.setdefault(mr.user_id, []).append({
            "app_id": a.id,
            "app_name": a.name,
            "number": a.number,
        })

    out: list[dict[str, Any]] = []
    for u in users:
        admin_flag = is_admin_user(u)
        sm_flag = is_site_manager_user(u)
        u_teams = mem_by_user.get(u.id or 0, [])
        is_any_lead = any(m["role"] == "lead" and m["approval_status"] == "approved" for m in u_teams)
        out.append({
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "network_id": u.network_id,
            "is_admin": admin_flag,
            "is_site_manager": sm_flag,
            "is_lead": is_any_lead,
            "teams": u_teams,
            "app_manager_for": mgr_by_user.get(u.id or 0, []),
            "created_at": iso_utc(u.created_at),
        })
    out.sort(key=lambda r: (0 if r["is_admin"] else 1 if r["is_site_manager"] else 2 if r["is_lead"] else 3, r["name"]))
    return out


@router.patch("/admin/users/{user_id}/roles")
def admin_update_user_roles(
    user_id: int,
    body: UpdateUserRolesRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    target = session.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if body.is_admin is not None:
        if not body.is_admin and is_admin_user(target):
            other_admins = [
                u for u in session.exec(select(User)).all() if u.id != target.id and is_admin_user(u)
            ]
            if not other_admins:
                raise HTTPException(status_code=400, detail="Cannot remove Admin role from the last remaining Admin.")
        target.is_admin = bool(body.is_admin)
        # Keep AD CN group list cleanly synchronized so is_admin_user() reflects the toggle immediately
        cns = [c for c in (target.cn_groups or []) if str(c).upper() != "PFZ-OPT-ADMIN"]
        if body.is_admin:
            cns.append("PFZ-OPT-ADMIN")
        target.cn_groups = cns

    if body.is_site_manager is not None:
        target.is_site_manager = bool(body.is_site_manager)
        cns = [c for c in (target.cn_groups or []) if str(c).upper() != "PFZ-OPT-SITE-MANAGER"]
        if body.is_site_manager:
            cns.append("PFZ-OPT-SITE-MANAGER")
        target.cn_groups = cns

    session.add(target)
    record_audit(
        session,
        admin.id,
        "admin.user.roles",
        target.email,
        {"is_admin": target.is_admin, "is_site_manager": target.is_site_manager},
    )
    session.commit()
    session.refresh(target)
    return {
        "id": target.id,
        "name": target.name,
        "email": target.email,
        "network_id": target.network_id,
        "is_admin": is_admin_user(target),
        "is_site_manager": is_site_manager_user(target),
    }


@router.get("/approvals")
def list_approvals(
    status_filter: str = Query(default="pending", alias="status"),
    reviewer: User = Depends(require_approver),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Approvals Queue accessible to Admins (all requests including Global Custom Agents) and Site Managers."""
    admin_flag = is_admin_user(reviewer)
    stmt = select(ApprovalRequest).order_by(col(ApprovalRequest.created_at).desc())
    if not admin_flag:
        stmt = stmt.where(ApprovalRequest.request_type != "agent_global")
    if status_filter in ("pending", "approved", "rejected"):
        stmt = stmt.where(ApprovalRequest.status == status_filter)
    rows = session.exec(stmt).all()
    pending_stmt = select(func.count()).select_from(ApprovalRequest).where(ApprovalRequest.status == "pending")
    if not admin_flag:
        pending_stmt = pending_stmt.where(ApprovalRequest.request_type != "agent_global")
    pending_count = session.exec(pending_stmt).one()
    return {
        "pending_count": int(pending_count),
        "items": [_serialize_approval(session, r) for r in rows],
    }


@router.get("/approvals/mine")
def list_my_approvals(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = session.exec(
        select(ApprovalRequest)
        .where(ApprovalRequest.requester_user_id == user.id)
        .order_by(col(ApprovalRequest.created_at).desc())
    ).all()
    return [_serialize_approval(session, r) for r in rows]


@router.post("/approvals/{request_id}/decision")
def decide_approval(
    request_id: int,
    body: ApprovalDecisionRequest,
    reviewer: User = Depends(require_approver),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    req = session.get(ApprovalRequest, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail=f"Request has already been {req.status}.")

    decision = body.decision.strip().lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'.")

    new_status = "approved" if decision == "approve" else "rejected"
    req.status = new_status
    req.decision_note = (body.note or "").strip()
    req.decided_by_user_id = reviewer.id
    req.decided_at = utcnow()
    session.add(req)

    # Apply decision to the underlying Team / TeamMember / TeamApplication record
    if req.request_type == "team_create" and req.team_id:
        team = session.get(Team, req.team_id)
        if team:
            team.approval_status = new_status
            session.add(team)
        tm = session.exec(
            select(TeamMember).where(
                TeamMember.team_id == req.team_id,
                TeamMember.user_id == req.requester_user_id,
            )
        ).first()
        if tm:
            tm.approval_status = new_status
            session.add(tm)

    elif req.request_type == "team_join" and req.team_id:
        tm = session.exec(
            select(TeamMember).where(
                TeamMember.team_id == req.team_id,
                TeamMember.user_id == req.requester_user_id,
            )
        ).first()
        if tm:
            tm.approval_status = new_status
            session.add(tm)

    elif req.request_type == "app_onboard" and req.team_app_id:
        app = session.get(TeamApplication, req.team_app_id)
        if app:
            app.approval_status = new_status
            app.updated_at = utcnow()
            session.add(app)

    elif req.request_type == "agent_global" and getattr(req, "agent_id", None):
        if not is_admin_user(reviewer):
            raise HTTPException(status_code=403, detail="Only Admins can approve or reject custom agent publishing requests.")
        ag = session.get(AgentDefinition, req.agent_id)
        if ag:
            ag.approval_status = new_status
            if new_status == "approved":
                if not ag.visibility:
                    ag.visibility = "global"
                ag.enabled = True
            ag.updated_at = utcnow()
            session.add(ag)

    record_audit(
        session,
        reviewer.id,
        f"approval.{decision}",
        f"{req.request_type}:{req.target_label}",
        {"request_id": req.id, "note": req.decision_note},
    )
    session.commit()
    session.refresh(req)
    return _serialize_approval(session, req)


# ---------------------------------------------------------------------------
# Guardrails Policy & Live Simulator (Admin Only)
# ---------------------------------------------------------------------------


class GuardrailsUpdateRequest(BaseModel):
    enabled: bool | None = None
    mode: str | None = None  # strict | standard | monitor
    use_llm_classifier: bool | None = None
    classifier_model: str | None = None
    block_off_topic: bool | None = None
    block_unsafe_nsfw: bool | None = None
    block_prompt_injection: bool | None = None
    block_pii_secrets: bool | None = None
    allowed_topics: list[str] | None = None
    blocked_topics: list[str] | None = None
    custom_blocked_keywords: list[str] | None = None
    custom_allowed_keywords: list[str] | None = None
    refusal_message: str | None = None


class GuardrailsTestRequest(BaseModel):
    prompt: str


def _guardrails_admin_payload(session: Session) -> dict[str, Any]:
    from ..models import AuditLog

    policy = get_guardrails_policy(session)
    rows = session.exec(
        select(AuditLog, User)
        .join(User, User.id == AuditLog.user_id)
        .where(col(AuditLog.action).in_(["guardrail.blocked", "guardrail.monitored"]))
        .order_by(col(AuditLog.created_at).desc())
        .limit(50)
    ).all()
    blocked_count = sum(1 for log, _ in rows if log.action == "guardrail.blocked")
    monitored_count = sum(1 for log, _ in rows if log.action == "guardrail.monitored")
    recent_events = [
        {
            "id": log.id,
            "action": log.action,
            "user": u.name,
            "user_email": u.email,
            "category": log.target,
            "detail": log.detail or {},
            "created_at": iso_utc(log.created_at),
        }
        for log, u in rows
    ]
    return {
        "policy": policy,
        "stats": {
            "blocked_count": blocked_count,
            "monitored_count": monitored_count,
        },
        "recent_events": recent_events,
    }


@router.get("/admin/guardrails")
def admin_get_guardrails(
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return _guardrails_admin_payload(session)


@router.patch("/admin/guardrails")
def admin_update_guardrails(
    body: GuardrailsUpdateRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    save_guardrails_policy(session, updates)
    record_audit(
        session,
        admin.id,
        "admin.guardrails.update",
        "guardrails_policy",
        {"updated_keys": sorted(updates.keys())},
    )
    session.commit()
    return _guardrails_admin_payload(session)


@router.post("/admin/guardrails/test")
async def admin_test_guardrails(
    body: GuardrailsTestRequest,
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    verdict = await evaluate_prompt_guardrail(
        session,
        body.prompt,
        has_attachments=False,
        has_app_context=False,
        force_evaluate=True,
    )
    return verdict
