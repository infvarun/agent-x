from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlmodel import Session, col, func, select

from ..auth import (
    can_approve_requests,
    get_current_user,
    is_admin_user,
    is_site_manager_user,
    normalize_cn_group,
    record_audit,
    user_view,
)
from ..db import get_session
from ..harness.features import get_feature_flags
from ..models import AppManager, ApprovalRequest, Team, TeamApplication, TeamMember, User

router = APIRouter(prefix="/api", tags=["teams"])


class CreateTeamRequest(BaseModel):
    name: str
    description: str = ""
    lead_cn_group: str = ""
    member_cn_group: str = ""


class UpdateTeamRequest(BaseModel):
    description: str | None = None
    lead_cn_group: str | None = None
    member_cn_group: str | None = None


class AddMemberRequest(BaseModel):
    user_id: int | None = None
    email: str | None = None
    role: str = "member"  # "lead" | "member"


class UpdateMemberRequest(BaseModel):
    role: str  # "lead" | "member"


def _initials(name: str) -> str:
    parts = [p[0] for p in name.split() if p]
    return "".join(parts[:2]).upper() or "TM"


def _team_summary(session: Session, team: Team, current_user: User) -> dict:
    members = session.exec(
        select(TeamMember, User)
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.team_id == team.id)
        .order_by(col(TeamMember.role), col(User.name))
    ).all()
    team_apps = session.exec(select(TeamApplication).where(TeamApplication.team_id == team.id)).all()
    app_ids = [a.id for a in team_apps if a.id is not None]
    mgr_rows = (
        session.exec(select(AppManager).where(col(AppManager.team_app_id).in_(app_ids))).all()
        if app_ids
        else []
    )
    managed_by_user: dict[int, list[int]] = {}
    for mr in mgr_rows:
        managed_by_user.setdefault(mr.user_id, []).append(mr.team_app_id)

    approved_members = [(m, u) for m, u in members if (m.approval_status or "approved") == "approved"]
    my_membership = next((m for m, _ in members if m.user_id == current_user.id), None)
    my_approved = bool(my_membership and (my_membership.approval_status or "approved") == "approved")
    team_status = team.approval_status or "approved"
    can_view_private = is_admin_user(current_user) or my_approved
    can_onboard = team_status == "approved" and (
        is_admin_user(current_user) or (my_approved and my_membership is not None and my_membership.role == "lead")
    )
    visible_members = [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "title": "",
            "network_id": u.network_id,
            "role": m.role,
            "approval_status": m.approval_status or "approved",
            "is_admin": is_admin_user(u),
            "is_site_manager": is_site_manager_user(u),
            "managed_app_ids": managed_by_user.get(u.id or 0, []),
        }
        for m, u in members
        if (m.approval_status or "approved") != "rejected"
        and (can_view_private or u.id == current_user.id)
    ]
    return {
        "id": team.id,
        "name": team.name,
        "initials": _initials(team.name),
        "description": team.description,
        "lead_cn_group": team.lead_cn_group if can_view_private else "",
        "member_cn_group": team.member_cn_group if can_view_private else "",
        "approval_status": team_status,
        "leads": (
            [{"id": u.id, "name": u.name, "email": u.email} for m, u in approved_members if m.role == "lead"]
            if can_view_private
            else []
        ),
        "member_count": len(approved_members),
        "app_count": len([a for a in team_apps if (a.approval_status or "approved") != "rejected"])
        if can_view_private
        else 0,
        "my_role": my_membership.role if my_approved and my_membership else None,
        "my_requested_role": my_membership.role if my_membership else None,
        "my_approval_status": (my_membership.approval_status or "approved") if my_membership else None,
        "can_onboard_app": can_onboard,
        "members": visible_members,
    }


def _require_lead(session: Session, team_id: int, user: User) -> None:
    if is_admin_user(user):
        return
    team = session.get(Team, team_id)
    if not team or (team.approval_status or "approved") != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Team must be approved by a Site Manager or Admin before managing membership.",
        )
    membership = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    ).first()
    if not membership or membership.role != "lead" or (membership.approval_status or "approved") != "approved":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an approved team lead can manage team membership")


@router.get("/users")
def list_users(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    users = session.exec(select(User).order_by(col(User.name))).all()
    return [user_view(u) for u in users]


@router.get("/teams")
def list_teams(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    teams = session.exec(select(Team).order_by(col(Team.name))).all()
    out: list[dict] = []
    for t in teams:
        t_status = t.approval_status or "approved"
        if t_status == "rejected" and not is_admin_user(user):
            continue
        if t_status == "pending":
            # Visible to requester, Admins, and Site Managers
            if not (can_approve_requests(user) or t.requested_by_user_id == user.id):
                continue
        out.append(_team_summary(session, t, user))
    return out


@router.post("/teams", status_code=status.HTTP_201_CREATED)
def create_team(
    body: CreateTeamRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    if not is_admin_user(user) and not get_feature_flags(session).get("self_service_team_creation", True):
        raise HTTPException(status_code=403, detail="Self-service team creation is currently disabled by Admin.")
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Team name is required")
    existing = session.exec(select(Team).where(func.lower(Team.name) == name.lower())).first()
    if existing:
        raise HTTPException(status_code=409, detail="A team with that name already exists")

    auto_approve = can_approve_requests(user)
    init_status = "approved" if auto_approve else "pending"
    team = Team(
        name=name,
        description=body.description.strip() or "Application support team.",
        lead_cn_group=normalize_cn_group(body.lead_cn_group),
        member_cn_group=normalize_cn_group(body.member_cn_group),
        approval_status=init_status,
        requested_by_user_id=user.id,
    )
    session.add(team)
    session.commit()
    session.refresh(team)
    session.add(
        TeamMember(
            team_id=team.id,
            user_id=user.id,
            role="lead",
            approval_status=init_status,
        )
    )
    if not auto_approve:
        session.add(
            ApprovalRequest(
                request_type="team_create",
                status="pending",
                requester_user_id=user.id,
                team_id=team.id,
                target_label=team.name,
                note=team.description,
            )
        )
    record_audit(session, user.id, "team.create", team.name, {"approval_status": init_status})
    session.commit()
    return _team_summary(session, team, user)


@router.patch("/teams/{team_id}")
def update_team(
    team_id: int,
    body: UpdateTeamRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    _require_lead(session, team_id, user)
    if body.description is not None:
        team.description = body.description.strip()
    if body.lead_cn_group is not None:
        team.lead_cn_group = normalize_cn_group(body.lead_cn_group)
    if body.member_cn_group is not None:
        team.member_cn_group = normalize_cn_group(body.member_cn_group)
    session.add(team)
    record_audit(
        session,
        user.id,
        "team.update_cn_groups",
        team.name,
        {"lead_cn_group": team.lead_cn_group, "member_cn_group": team.member_cn_group},
    )
    session.commit()
    session.refresh(team)
    return _team_summary(session, team, user)


@router.get("/teams/{team_id}")
def get_team(
    team_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    return _team_summary(session, team, user)


@router.post("/teams/{team_id}/join")
def join_team(
    team_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    if (team.approval_status or "approved") != "approved":
        raise HTTPException(status_code=403, detail="Cannot join a team that is still pending approval.")
    existing = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    ).first()
    auto_approve = can_approve_requests(user)
    init_status = "approved" if auto_approve else "pending"
    if not existing:
        session.add(TeamMember(team_id=team_id, user_id=user.id, role="member", approval_status=init_status))
        if not auto_approve:
            session.add(
                ApprovalRequest(
                    request_type="team_join",
                    status="pending",
                    requester_user_id=user.id,
                    team_id=team.id,
                    target_label=f"Join {team.name}",
                )
            )
        record_audit(session, user.id, "team.join", team.name, {"approval_status": init_status})
        session.commit()
    elif existing.approval_status == "rejected":
        existing.approval_status = init_status
        existing.role = "member"
        session.add(existing)
        if not auto_approve:
            session.add(
                ApprovalRequest(
                    request_type="team_join",
                    status="pending",
                    requester_user_id=user.id,
                    team_id=team.id,
                    target_label=f"Join {team.name}",
                )
            )
        record_audit(session, user.id, "team.join_retry", team.name, {"approval_status": init_status})
        session.commit()
    return _team_summary(session, team, user)


@router.delete("/teams/{team_id}/leave")
def leave_team(
    team_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    membership = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    ).first()
    if not membership:
        return _team_summary(session, team, user)
    if membership.role == "lead":
        other_leads = session.exec(
            select(TeamMember).where(
                TeamMember.team_id == team_id,
                TeamMember.role == "lead",
                TeamMember.user_id != user.id,
            )
        ).all()
        if not other_leads:
            raise HTTPException(status_code=400, detail="Assign another lead before leaving this team")
    session.delete(membership)
    record_audit(session, user.id, "team.leave", team.name)
    session.commit()
    return _team_summary(session, team, user)


@router.post("/teams/{team_id}/members")
def add_member(
    team_id: int,
    body: AddMemberRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    _require_lead(session, team_id, user)
    if body.role not in ("lead", "member"):
        raise HTTPException(status_code=400, detail="Role must be 'lead' or 'member'")

    target: User | None = None
    if body.user_id is not None:
        target = session.get(User, body.user_id)
    elif body.email:
        target = session.exec(select(User).where(User.email == body.email.strip().lower())).first()
    if not target:
        raise HTTPException(status_code=404, detail="Target user not found")

    existing = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == target.id)
    ).first()
    if existing:
        existing.role = body.role
        session.add(existing)
    else:
        session.add(TeamMember(team_id=team_id, user_id=target.id, role=body.role))
    record_audit(session, user.id, "team.member_add", team.name, {"member": target.email, "role": body.role})
    session.commit()
    return _team_summary(session, team, user)


@router.patch("/teams/{team_id}/members/{member_user_id}")
def update_member_role(
    team_id: int,
    member_user_id: int,
    body: UpdateMemberRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    _require_lead(session, team_id, user)
    if body.role not in ("lead", "member"):
        raise HTTPException(status_code=400, detail="Role must be 'lead' or 'member'")
    membership = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == member_user_id)
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Member not found")
    if membership.role == "lead" and body.role != "lead":
        leads = session.exec(select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.role == "lead")).all()
        if len(leads) <= 1:
            raise HTTPException(status_code=400, detail="A team must have at least one lead")
    membership.role = body.role
    session.add(membership)
    record_audit(session, user.id, "team.member_role", team.name, {"user_id": member_user_id, "role": body.role})
    session.commit()
    return _team_summary(session, team, user)


@router.delete("/teams/{team_id}/members/{member_user_id}")
def remove_member(
    team_id: int,
    member_user_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    team = session.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    _require_lead(session, team_id, user)
    membership = session.exec(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == member_user_id)
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Member not found")
    if membership.role == "lead":
        leads = session.exec(select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.role == "lead")).all()
        if len(leads) <= 1:
            raise HTTPException(status_code=400, detail="Cannot remove the only lead on this team")
    session.delete(membership)
    record_audit(session, user.id, "team.member_remove", team.name, {"user_id": member_user_id})
    session.commit()
    return _team_summary(session, team, user)
