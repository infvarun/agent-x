import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..auth import can_approve_requests, get_current_user, is_admin_user, record_audit
from ..db import engine, get_session
from ..harness.config_copilot import stream_config_copilot
from ..harness.environments import ENV_COLOR_PALETTE, RESERVED_CONFIG_KEYS, get_app_environments
from ..integrations import mock_data
from ..integrations.registry import get_itsm, get_observability
from ..models import (
    AppManager,
    ApprovalRequest,
    Team,
    TeamApplication,
    TeamMember,
    User,
    iso_utc,
    utcnow,
)

router = APIRouter(prefix="/api", tags=["applications"])

_RESERVED_CONFIG_KEYS = RESERVED_CONFIG_KEYS


def find_duplicate_app_in_user_teams(
    session: Session,
    user_id: int,
    target_team_id: int,
    ci_sys_id: str,
) -> tuple[Team, TeamApplication] | None:
    """Return (other_team, existing_app) if this user already belongs to another team that has this app."""
    memberships = session.exec(select(TeamMember).where(TeamMember.user_id == user_id)).all()
    other_team_ids = [m.team_id for m in memberships if m.team_id != target_team_id]
    if not other_team_ids:
        return None
    conflict = session.exec(
        select(TeamApplication).where(
            col(TeamApplication.team_id).in_(other_team_ids),
            TeamApplication.ci_sys_id == ci_sys_id,
        )
    ).first()
    if not conflict:
        return None
    other_team = session.get(Team, conflict.team_id)
    if not other_team:
        return None
    return other_team, conflict


def _validate_environments_config(cfg: dict[str, Any]) -> None:
    if not isinstance(cfg.get("environments"), list):
        return
    envs = cfg["environments"]
    if len(envs) > len(ENV_COLOR_PALETTE):
        raise HTTPException(status_code=400, detail=f"At most {len(ENV_COLOR_PALETTE)} environments are supported per application.")
    seen_names: set[str] = set()
    seen_colors: set[str] = set()
    for item in envs:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        color = str(item.get("color") or "").strip().lower()
        if not name:
            raise HTTPException(status_code=400, detail="Every environment must have a non-empty name.")
        if name.lower() in seen_names:
            raise HTTPException(status_code=400, detail=f"Duplicate environment name '{name}'.")
        seen_names.add(name.lower())
        if color:
            if color in seen_colors:
                raise HTTPException(status_code=400, detail=f"Environment color '{color}' is already used by another environment on this app. Each environment must have a unique color.")
            seen_colors.add(color)


class LinkAppRequest(BaseModel):
    ci_sys_id: str


class UpdateAppRequest(BaseModel):
    config: dict[str, Any] | None = None
    runbook: str | None = None


class ConfigCopilotRequest(BaseModel):
    prompt: str
    environment: str = "Production"
    model: str | None = None
    history: list[dict[str, str]] = []


class DelegateAppManagerRequest(BaseModel):
    user_id: int


def _is_approved_lead(session: Session, team_id: int, user: User) -> bool:
    if is_admin_user(user):
        return True
    team = session.get(Team, team_id)
    if not team or (team.approval_status or "approved") != "approved":
        return False
    m = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    ).first()
    return bool(m and m.role == "lead" and (m.approval_status or "approved") == "approved")


def _is_approved_member(session: Session, team_id: int, user: User) -> bool:
    if is_admin_user(user):
        return True
    team = session.get(Team, team_id)
    if not team or (team.approval_status or "approved") != "approved":
        return False
    m = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    ).first()
    return bool(m and (m.approval_status or "approved") == "approved")


def _is_delegated_app_manager(session: Session, app_id: int, user_id: int) -> bool:
    row = session.exec(
        select(AppManager).where(AppManager.team_app_id == app_id, AppManager.user_id == user_id)
    ).first()
    return row is not None


def _can_configure_app(session: Session, app: TeamApplication, user: User) -> bool:
    if (app.approval_status or "approved") != "approved":
        return False
    if is_admin_user(user):
        return True
    if _is_approved_lead(session, app.team_id, user):
        return True
    if _is_approved_member(session, app.team_id, user) and _is_delegated_app_manager(session, app.id, user.id):
        return True
    return False


def _app_managers_list(session: Session, app_id: int) -> list[dict[str, Any]]:
    rows = session.exec(
        select(AppManager, User)
        .join(User, User.id == AppManager.user_id)
        .where(AppManager.team_app_id == app_id)
        .order_by(col(User.name))
    ).all()
    return [
        {
            "id": u.id,
            "user_id": u.id,
            "name": u.name,
            "email": u.email,
            "network_id": u.network_id,
        }
        for _, u in rows
    ]


def _app_view(
    app: TeamApplication,
    team_name: str | None = None,
    session: Session | None = None,
    user: User | None = None,
) -> dict[str, Any]:
    cfg = app.config or {}
    envs = get_app_environments(cfg)
    has_configured_env = any(
        bool(((cfg.get(e["name"]) or {}).get("assignment_group") or "").strip())
        for e in envs
    ) or bool(((cfg.get("Production") or {}).get("assignment_group") or "").strip())
    app_status = app.approval_status or "approved"
    managers = _app_managers_list(session, app.id) if (session and app.id is not None) else []
    can_cfg = _can_configure_app(session, app, user) if (session and user) else (app_status == "approved")
    can_ws = (
        app_status == "approved" and _is_approved_member(session, app.team_id, user)
        if (session and user)
        else (app_status == "approved")
    )
    is_mgr = bool(
        session
        and user
        and (
            _is_approved_lead(session, app.team_id, user)
            or (app.id is not None and _is_delegated_app_manager(session, app.id, user.id))
        )
    )
    view: dict[str, Any] = {
        "id": app.id,
        "team_id": app.team_id,
        "ci_sys_id": app.ci_sys_id,
        "name": app.name,
        "number": app.number,
        "kind": app.kind,
        "config": cfg,
        "environments": envs,
        "runbook": app.runbook,
        "approval_status": app_status,
        "configured": has_configured_env and app_status == "approved",
        "can_configure": can_cfg,
        "can_access_workspace": can_ws,
        "is_app_manager": is_mgr,
        "app_managers": managers,
        "updated_at": iso_utc(app.updated_at),
    }
    if team_name is not None:
        view["team_name"] = team_name
    return view


def _env_cfg(app: TeamApplication, environment: str = "Production") -> dict[str, Any]:
    cfg = app.config or {}
    if isinstance(cfg.get(environment), dict):
        return cfg[environment]
    # Case-insensitive match across configured environments
    req_low = (environment or "").strip().lower()
    for k, v in cfg.items():
        if k not in _RESERVED_CONFIG_KEYS and isinstance(v, dict) and k.lower() == req_low:
            return v
    # Fall back to Production or first configured environment
    if isinstance(cfg.get("Production"), dict):
        return cfg["Production"]
    envs = get_app_environments(cfg)
    if envs and isinstance(cfg.get(envs[0]["name"]), dict):
        return cfg[envs[0]["name"]]
    return {}


@router.get("/environments/palette")
def get_environment_palette(_: User = Depends(get_current_user)) -> list[dict[str, str]]:
    """Return the 20 reserved unique environment colors."""
    return ENV_COLOR_PALETTE


@router.get("/cmdb/search")
async def search_cmdb(
    q: str = Query(default=""),
    limit: int = Query(default=25, le=100),
    _: User = Depends(get_current_user),
) -> list[dict]:
    return await get_itsm().search_cmdb(q, limit=limit)


@router.get("/my-apps")
def list_my_apps(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    """List onboarded applications across every approved team the signed-in user belongs to."""
    rows = session.exec(
        select(TeamApplication, Team.name)
        .join(Team, Team.id == TeamApplication.team_id)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(
            TeamMember.user_id == user.id,
            TeamMember.approval_status == "approved",
            Team.approval_status == "approved",
            TeamApplication.approval_status != "rejected",
        )
        .order_by(col(TeamApplication.name))
    ).all()
    return [_app_view(app, team_name=team_name, session=session, user=user) for app, team_name in rows]


@router.get("/my-apps/pulse")
async def list_my_apps_pulse(
    team_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    """Return lightweight live health & open-work pulse for the signed-in user's onboarded apps."""
    stmt = (
        select(TeamApplication, Team.name)
        .join(Team, Team.id == TeamApplication.team_id)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(
            TeamMember.user_id == user.id,
            TeamMember.approval_status == "approved",
            Team.approval_status == "approved",
            TeamApplication.approval_status != "rejected",
        )
        .order_by(col(TeamApplication.name))
    )
    if team_id is not None:
        stmt = stmt.where(TeamApplication.team_id == team_id)
    rows = session.exec(stmt).all()
    if not rows:
        return []

    itsm = get_itsm()
    obs = get_observability()

    def _initials(name: str) -> str:
        parts = [p for p in (name or "").replace("-", " ").split() if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        return (name or "AP")[:2].upper()

    async def _pulse_one(app: TeamApplication, team_name: str) -> dict[str, Any]:
        view = _app_view(app, team_name=team_name, session=session, user=user)
        base: dict[str, Any] = {
            "app_id": app.id,
            "team_id": app.team_id,
            "team_name": team_name,
            "name": app.name,
            "number": app.number,
            "initials": _initials(app.name),
            "configured": bool(view.get("configured")),
            "approval_status": view.get("approval_status") or "approved",
            "can_configure": bool(view.get("can_configure")),
            "health": None,
            "open_incidents": 0,
            "critical_incidents": 0,
            "open_problems": 0,
            "top_incident": None,
            "app": view,
        }
        if base["approval_status"] != "approved" or not base["configured"]:
            return base

        envs = view.get("environments") or []
        default_env = envs[0]["name"] if envs and isinstance(envs[0], dict) and envs[0].get("name") else "Production"
        cfg = _env_cfg(app, default_env)
        group = (cfg.get("assignment_group") or "").strip()
        service = (cfg.get("service") or "").strip()
        offering = (cfg.get("offering") or "").strip()
        entity = (cfg.get("dynatrace_entity") or "").strip()

        async def _safe_incidents() -> list[dict[str, Any]]:
            if not group:
                return []
            try:
                return await itsm.list_incidents(group, service=service, offering=offering, state="all")
            except Exception:
                return []

        async def _safe_entity() -> dict[str, Any] | None:
            if not entity:
                return None
            try:
                return await obs.get_entity(entity)
            except Exception:
                return None

        async def _safe_problems() -> list[dict[str, Any]]:
            if not entity:
                return []
            try:
                return await obs.list_problems(entity, hours=72)
            except Exception:
                return []

        incidents, dt_entity, dt_problems = await asyncio.gather(
            _safe_incidents(),
            _safe_entity(),
            _safe_problems(),
        )
        open_incs = [
            inc for inc in incidents
            if str(inc.get("state") or "").strip().lower() not in ("resolved", "closed", "cancelled", "canceled")
        ]
        crit_incs = [
            inc for inc in open_incs
            if str(inc.get("priority") or "").strip().startswith(("1", "2"))
        ]
        open_probs = [
            p for p in dt_problems
            if str(p.get("status") or "").strip().upper() == "OPEN"
        ]
        sorted_incs = sorted(open_incs, key=lambda r: str(r.get("priority") or "9"))
        top = sorted_incs[0] if sorted_incs else None

        base["health"] = (dt_entity or {}).get("health") if isinstance(dt_entity, dict) else None
        base["open_incidents"] = len(open_incs)
        base["critical_incidents"] = len(crit_incs)
        base["open_problems"] = len(open_probs)
        base["top_incident"] = (
            {
                "number": str(top.get("number") or ""),
                "priority": str(top.get("priority") or ""),
                "short_description": str(top.get("short_description") or ""),
            }
            if top
            else None
        )
        return base

    return list(await asyncio.gather(*(_pulse_one(a, tn) for a, tn in rows[:12])))


@router.get("/teams/{team_id}/apps")
def list_team_apps(
    team_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    apps = session.exec(
        select(TeamApplication)
        .where(TeamApplication.team_id == team_id, TeamApplication.approval_status != "rejected")
        .order_by(col(TeamApplication.name))
    ).all()
    return [_app_view(a, session=session, user=user) for a in apps]


@router.post("/teams/{team_id}/apps", status_code=status.HTTP_201_CREATED)
async def link_team_app(
    team_id: int,
    body: LinkAppRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    if (team.approval_status or "approved") != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Team must be approved by a Site Manager or Admin before onboarding applications.",
        )
    if not _is_approved_lead(session, team_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an approved Team Lead can onboard applications. Team Members cannot onboard apps.",
        )

    existing = session.exec(
        select(TeamApplication).where(
            TeamApplication.team_id == team_id,
            TeamApplication.ci_sys_id == body.ci_sys_id,
        )
    ).first()
    if existing and (existing.approval_status or "approved") != "rejected":
        return _app_view(existing, session=session, user=user)

    # Enforce cross-team uniqueness: a user cannot add the same app to two different teams they belong to
    dup = find_duplicate_app_in_user_teams(session, user.id, team_id, body.ci_sys_id)
    if dup:
        other_team, other_app = dup
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{other_app.name} ({other_app.number}) is already onboarded in another team you belong to "
                f"('{other_team.name}'). You cannot add the same application to two different teams you are part of."
            ),
        )

    ci = await get_itsm().get_ci(body.ci_sys_id)
    if not ci:
        raise HTTPException(status_code=404, detail="CMDB application not found")

    auto_approve = can_approve_requests(user)
    init_status = "approved" if auto_approve else "pending"

    entity = ci.get("dynatrace_entity", "")
    group = ci.get("support_group", "")
    service = ci.get("service", "")
    config: dict[str, Any] = {
        "environments": [],
        "cmdb_defaults": {
            "assignment_group": group,
            "service": service,
            "offering": "",
            "dynatrace_entity": entity,
        },
        "skills": [],
        "tools": [],
    }
    if existing and existing.approval_status == "rejected":
        existing.approval_status = init_status
        existing.requested_by_user_id = user.id
        existing.updated_at = utcnow()
        app = existing
        session.add(app)
    else:
        app = TeamApplication(
            team_id=team_id,
            ci_sys_id=ci["sys_id"],
            name=ci["name"],
            number=ci["number"],
            kind=ci.get("kind", "Custom"),
            config=config,
            runbook=mock_data.RUNBOOKS.get(ci["sys_id"], f"# {ci['name']} — Operations runbook\n\nAdd triage steps and escalation paths here.\n"),
            approval_status=init_status,
            requested_by_user_id=user.id,
        )
        session.add(app)
    session.commit()
    session.refresh(app)

    if not auto_approve:
        session.add(
            ApprovalRequest(
                request_type="app_onboard",
                status="pending",
                requester_user_id=user.id,
                team_id=team.id,
                team_app_id=app.id,
                target_label=f"{app.name} ({app.number}) → {team.name}",
            )
        )
    record_audit(session, user.id, "app.link", f"{team.name}/{app.number}", {"approval_status": init_status})
    session.commit()
    session.refresh(app)
    return _app_view(app, session=session, user=user)


@router.get("/apps/{app_id}")
def get_app(
    app_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    return _app_view(app, session=session, user=user)


@router.patch("/apps/{app_id}")
def update_app(
    app_id: int,
    body: UpdateAppRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if (app.approval_status or "approved") != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Application is pending Site Manager or Admin approval and cannot be configured yet.",
        )
    if not _can_configure_app(session, app, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a Team Lead or delegated App Manager can configure this application.",
        )
    if body.config is not None:
        _validate_environments_config(body.config)
        # Keep backward-compatible check only for legacy payloads without `environments` list
        if "environments" not in body.config:
            prod_queue = ((body.config.get("Production") or {}).get("assignment_group") or "").strip()
            if not prod_queue:
                raise HTTPException(status_code=400, detail="Production ServiceNow assignment group is required")
        app.config = body.config
    if body.runbook is not None:
        app.runbook = body.runbook
    app.updated_at = utcnow()
    session.add(app)
    record_audit(session, user.id, "app.configure", f"{app.number} ({app.name})")
    session.commit()
    session.refresh(app)
    return _app_view(app, session=session, user=user)


@router.get("/apps/{app_id}/managers")
def list_app_managers(
    app_id: int,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    return _app_managers_list(session, app_id)


@router.post("/apps/{app_id}/managers", status_code=status.HTTP_201_CREATED)
def delegate_app_manager(
    app_id: int,
    body: DelegateAppManagerRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if not _is_approved_lead(session, app.team_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a Team Lead (or Admin) can delegate the App Manager role.",
        )
    target = session.get(User, body.user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Target user not found")
    tm = session.exec(
        select(TeamMember).where(
            TeamMember.team_id == app.team_id,
            TeamMember.user_id == target.id,
            TeamMember.approval_status == "approved",
        )
    ).first()
    if not tm:
        raise HTTPException(status_code=400, detail="User must be an approved member of this app's team.")
    existing = session.exec(
        select(AppManager).where(AppManager.team_app_id == app.id, AppManager.user_id == target.id)
    ).first()
    if not existing:
        session.add(AppManager(team_app_id=app.id, user_id=target.id, granted_by_user_id=user.id))
        record_audit(session, user.id, "app.delegate_manager", f"{app.number}/{target.email}")
        session.commit()
    return _app_view(app, session=session, user=user)


@router.delete("/apps/{app_id}/managers/{target_user_id}")
def revoke_app_manager(
    app_id: int,
    target_user_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if not _is_approved_lead(session, app.team_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a Team Lead (or Admin) can revoke the App Manager role.",
        )
    row = session.exec(
        select(AppManager).where(AppManager.team_app_id == app.id, AppManager.user_id == target_user_id)
    ).first()
    if row:
        session.delete(row)
        record_audit(session, user.id, "app.revoke_manager", f"{app.number}/user#{target_user_id}")
        session.commit()
    return _app_view(app, session=session, user=user)


@router.delete("/apps/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def unlink_app(
    app_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if not _is_approved_lead(session, app.team_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a Team Lead (or Admin) can offboard an application.",
        )
    for mr in session.exec(select(AppManager).where(AppManager.team_app_id == app.id)).all():
        session.delete(mr)
    for ar in session.exec(select(ApprovalRequest).where(ApprovalRequest.team_app_id == app.id)).all():
        session.delete(ar)
    record_audit(session, user.id, "app.unlink", f"{app.number} ({app.name})")
    session.delete(app)
    session.commit()


@router.get("/apps/{app_id}/workspace")
async def get_workspace_snapshot(
    app_id: int,
    environment: str = Query(default="Production"),
    metric: str = Query(default="response_time"),
    hours: int = Query(default=6, ge=1, le=72),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Single parallel snapshot endpoint for the app workspace (eliminates client waterfalls)."""
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if (app.approval_status or "approved") != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Application is pending Site Manager or Admin approval.",
        )
    if not _is_approved_member(session, app.team_id, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be an approved member of this team to access Command Center.",
        )
    cfg = _env_cfg(app, environment)
    group = (cfg.get("assignment_group") or "").strip()
    service = (cfg.get("service") or "").strip()
    offering = (cfg.get("offering") or "").strip()
    entity = (cfg.get("dynatrace_entity") or "").strip()

    itsm = get_itsm()
    obs = get_observability()

    async def empty_list() -> list:
        return []

    async def none_val() -> None:
        return None

    incidents, changes, requests, dt_entity, dt_problems, dt_metric = await asyncio.gather(
        itsm.list_incidents(group, service=service, offering=offering, state="all") if group else empty_list(),
        itsm.list_changes(group) if group else empty_list(),
        itsm.list_requests(group) if group else empty_list(),
        obs.get_entity(entity) if entity else none_val(),
        obs.list_problems(entity, hours=72) if entity else empty_list(),
        obs.get_metrics(entity, metric, hours=hours) if entity else none_val(),
    )

    return {
        "app": _app_view(app, session=session, user=user),
        "environment": environment,
        "connectors": {"itsm": itsm.name, "observability": obs.name},
        "incidents": incidents,
        "changes": changes,
        "requests": requests,
        "dynatrace": {
            "entity": dt_entity,
            "problems": dt_problems,
            "metric": dt_metric,
        },
    }


@router.get("/apps/{app_id}/incidents/{number}")
async def get_incident_detail(
    app_id: int,
    number: str,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    if not session.get(TeamApplication, app_id):
        raise HTTPException(status_code=404, detail="Application not found")
    row = await get_itsm().get_incident(number)
    if not row:
        raise HTTPException(status_code=404, detail="Incident not found")
    return row


@router.post("/apps/{app_id}/config-copilot")
async def app_config_copilot(
    app_id: int,
    body: ConfigCopilotRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if (app.approval_status or "approved") != "approved":
        raise HTTPException(status_code=403, detail="Application is pending Site Manager or Admin approval.")
    if not _can_configure_app(session, app, user):
        raise HTTPException(
            status_code=403,
            detail="Only a Team Lead or delegated App Manager can configure this application.",
        )
    if not body.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")
    user_id = user.id

    async def event_stream():
        with Session(engine) as s:
            live_app = s.get(TeamApplication, app_id)
            live_user = s.get(User, user_id)
            if not live_app or not live_user:
                return
            async for chunk in stream_config_copilot(
                s,
                live_app,
                live_user,
                prompt=body.prompt,
                environment=body.environment,
                model_ref=body.model,
                history=body.history,
            ):
                yield chunk

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.get("/apps/{app_id}/telemetry")
async def get_telemetry(
    app_id: int,
    metric: str = Query(default="response_time"),
    hours: int = Query(default=6, ge=1, le=72),
    environment: str = Query(default="Production"),
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    app = session.get(TeamApplication, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    entity = (_env_cfg(app, environment).get("dynatrace_entity") or "").strip()
    if not entity:
        return {"entity": "", "metric": metric, "points": [], "baseline": None}
    return await get_observability().get_metrics(entity, metric, hours=hours)
