"""Authentication: PingFederate / Keycloak OAuth 2.0 (RS256 JWKS + Network ID + AD CN groups) + dev JWT."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlmodel import Session, func, select

from .config import get_settings
from .db import get_session
from .models import ApprovalRequest, AuditLog, Team, TeamMember, User

bearer = HTTPBearer(auto_error=False)
_CN_RE = re.compile(r"(?:^|,)\s*CN\s*=\s*([^,]+)", re.IGNORECASE)


def normalize_cn_group(raw: str) -> str:
    """Normalize an AD Distinguished Name (CN=PFZ-...,OU=...) or bare group name to its CN."""
    text = raw.strip()
    if not text:
        return ""
    m = _CN_RE.search(text)
    if m:
        return m.group(1).strip()
    return text


def parse_cn_groups(raw: Any) -> list[str]:
    """Parse AD CN groups from a claim (list of LDAP DNs, list of CNs, or delimited string)."""
    items: list[str] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and entry.strip():
                items.append(entry)
    elif isinstance(raw, str) and raw.strip():
        # Full single DN vs semicolon/whitespace-separated bare CNs
        if _CN_RE.search(raw):
            items.extend(part.strip() for part in raw.split(";") if part.strip())
        else:
            items.extend(part.strip() for part in re.split(r"[;,]", raw) if part.strip())

    seen: set[str] = set()
    parsed: list[str] = []
    for item in items:
        cn = normalize_cn_group(item)
        key = cn.lower()
        if cn and key not in seen:
            seen.add(key)
            parsed.append(cn)
    return parsed


def extract_network_id(claims: dict[str, Any]) -> str:
    """Extract Pfizer Network ID (NTID) from OAuth 2.0 claims."""
    settings = get_settings()
    candidates = [
        settings.oauth_network_id_claim,
        "ntid",
        "uid",
        "sAMAccountName",
        "preferred_username",
        "sub",
    ]
    for key in candidates:
        val = claims.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().upper()
    return ""


def extract_cn_groups(claims: dict[str, Any]) -> list[str]:
    """Extract and parse AD CN groups from OAuth 2.0 claims."""
    settings = get_settings()
    for key in (settings.oauth_groups_claim, "memberOf", "groups", "cn_groups"):
        raw = claims.get(key)
        if raw:
            parsed = parse_cn_groups(raw)
            if parsed:
                return parsed
    return []


def is_admin_user(user: User) -> bool:
    """Return True if the user is a Super User Admin (persisted flag or AD Admin CN group)."""
    if getattr(user, "is_admin", False):
        return True
    for cn in (user.cn_groups or []):
        up = str(cn or "").strip().upper()
        if up == "ADMIN" or up == "PFZ-OPT-ADMIN" or up.endswith("-ADMIN") or up.endswith("_ADMIN"):
            return True
    return False


def is_site_manager_user(user: User) -> bool:
    """Return True if the user is marked as Site Manager (can approve Team & App requests)."""
    if getattr(user, "is_site_manager", False):
        return True
    for cn in (user.cn_groups or []):
        up = str(cn or "").strip().upper()
        if up == "PFZ-OPT-SITE-MANAGER" or up.endswith("-SITE-MANAGER"):
            return True
    return False


def can_approve_requests(user: User) -> bool:
    """Return True if the user can approve/reject Team Create, Team Join, and App Onboarding requests."""
    return is_admin_user(user) or is_site_manager_user(user)


def is_lead_user(user: User) -> bool:
    """Return True if the user holds a Team Lead AD CN group."""
    for cn in (user.cn_groups or []):
        up = str(cn or "").strip().upper()
        if up.endswith("-LEAD") or up.endswith("_LEAD"):
            return True
    return False


def user_has_approved_team(session: Session, user: User) -> bool:
    """Return True if the user is an Admin or belongs to at least one approved team."""
    if is_admin_user(user):
        return True
    row = session.exec(
        select(TeamMember)
        .join(Team, Team.id == TeamMember.team_id)
        .where(
            TeamMember.user_id == user.id,
            TeamMember.approval_status == "approved",
            Team.approval_status == "approved",
        )
    ).first()
    return row is not None


def user_pending_request_count(session: Session, user: User) -> int:
    rows = session.exec(
        select(ApprovalRequest.id).where(
            ApprovalRequest.requester_user_id == user.id,
            ApprovalRequest.status == "pending",
        )
    ).all()
    return len(rows)


def user_view(user: User, session: Session | None = None) -> dict[str, Any]:
    admin_flag = is_admin_user(user)
    site_mgr_flag = is_site_manager_user(user)
    lead_flag = (not admin_flag) and is_lead_user(user)
    persona = "admin" if admin_flag else ("site_manager" if site_mgr_flag else ("lead" if lead_flag else "user"))
    view: dict[str, Any] = {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "title": "",
        "network_id": user.network_id,
        "cn_groups": list(user.cn_groups or []),
        "is_admin": admin_flag,
        "is_site_manager": site_mgr_flag,
        "can_approve": admin_flag or site_mgr_flag,
        "persona": persona,
    }
    if session is not None:
        view["has_approved_team"] = user_has_approved_team(session, user)
        view["pending_requests_count"] = user_pending_request_count(session, user)
    return view


def issue_dev_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "ntid": user.network_id,
        "email": user.email,
        "name": user.name,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
        "iss": "optimus-dev",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url)


def verify_oauth_access_token(token: str) -> dict[str, Any]:
    """Cryptographically verify a PingFederate / Keycloak RS256 OAuth 2.0 JWT against JWKS."""
    settings = get_settings()
    if not (settings.oidc_jwks_url and settings.oidc_issuer and settings.oidc_audience):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="OAuth 2.0 verification requires OIDC_JWKS_URL, OIDC_ISSUER, and OIDC_AUDIENCE.",
        )
    signing_key = _jwks_client(settings.oidc_jwks_url).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=settings.oidc_audience,
        issuer=settings.oidc_issuer,
    )


def sync_user_from_oauth_claims(session: Session, claims: dict[str, Any]) -> tuple[User, list[dict[str, str]]]:
    """Auto-provision or update a User by Network ID (fallback email) and sync CN-group Team roles."""
    settings = get_settings()
    ntid = extract_network_id(claims)
    email = str(claims.get(settings.oidc_email_claim) or claims.get("email") or "").strip().lower()
    if not email and ntid:
        email = f"{ntid.lower()}@pfizer.com"
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OAuth 2.0 token missing Network ID and email")

    cn_groups = extract_cn_groups(claims)
    display_name = str(claims.get("name") or "").strip()
    if not display_name:
        given = str(claims.get("given_name") or "").strip()
        family = str(claims.get("family_name") or "").strip()
        display_name = f"{given} {family}".strip() or ntid or email.split("@")[0]
    title = str(claims.get("jobTitle") or claims.get("title") or "").strip()

    user: User | None = None
    if ntid:
        user = session.exec(select(User).where(func.upper(User.network_id) == ntid.upper())).first()
    if not user:
        user = session.exec(select(User).where(func.lower(User.email) == email)).first()

    if not user:
        user = User(
            email=email,
            name=display_name,
            title=title or "Pfizer Digital Engineer",
            network_id=ntid,
            cn_groups=cn_groups,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
    else:
        changed = False
        if ntid and user.network_id != ntid:
            user.network_id = ntid
            changed = True
        if display_name and user.name != display_name:
            user.name = display_name
            changed = True
        if title and user.title != title:
            user.title = title
            changed = True
        if cn_groups and list(user.cn_groups or []) != cn_groups:
            user.cn_groups = list(cn_groups)
            changed = True
        if changed:
            session.add(user)
            session.commit()
            session.refresh(user)

    # Sync Team Lead / Member RBAC from AD CN groups
    synced_teams: list[dict[str, str]] = []
    if cn_groups:
        user_cn_set = {g.lower() for g in cn_groups}
        teams = session.exec(select(Team)).all()
        membership_changed = False
        for team in teams:
            lead_cn = normalize_cn_group(team.lead_cn_group).lower() if team.lead_cn_group else ""
            member_cn = normalize_cn_group(team.member_cn_group).lower() if team.member_cn_group else ""
            desired_role: str | None = None
            matched_group = ""
            if lead_cn and lead_cn in user_cn_set:
                desired_role = "lead"
                matched_group = normalize_cn_group(team.lead_cn_group)
            elif member_cn and member_cn in user_cn_set:
                desired_role = "member"
                matched_group = normalize_cn_group(team.member_cn_group)
            if not desired_role:
                continue

            existing = session.exec(
                select(TeamMember).where(TeamMember.team_id == team.id, TeamMember.user_id == user.id)
            ).first()
            if not existing:
                session.add(TeamMember(team_id=team.id, user_id=user.id, role=desired_role))
                membership_changed = True
                synced_teams.append({"team": team.name, "role": desired_role, "cn_group": matched_group})
            elif desired_role == "lead" and existing.role != "lead":
                existing.role = "lead"
                session.add(existing)
                membership_changed = True
                synced_teams.append({"team": team.name, "role": "lead", "cn_group": matched_group})
        if membership_changed:
            session.commit()

    return user, synced_teams


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
) -> User:
    settings = get_settings()
    if not creds:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    token = creds.credentials
    mode = settings.auth_mode.lower()
    try:
        header = jwt.get_unverified_header(token)
        alg = str(header.get("alg", ""))

        # RS256 OAuth 2.0 / OIDC JWT (PingFederate or local Keycloak)
        if mode in ("oidc", "oauth2") or (mode == "hybrid" and alg.startswith("RS")):
            claims = verify_oauth_access_token(token)
            user, _ = sync_user_from_oauth_claims(session, claims)
            return user

        # Local dev HS256 JWT (allowed in dev & hybrid modes)
        if mode in ("dev", "hybrid"):
            claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], issuer="optimus-dev")
            user_id = int(claims["sub"])
            user = session.get(User, user_id)
            if not user:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
            return user

        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unsupported auth token")
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid token: {exc}") from exc


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not is_admin_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges are required for this action.",
        )
    return user


def require_approver(user: User = Depends(get_current_user)) -> User:
    if not can_approve_requests(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Site Manager or Admin privileges are required to review approval requests.",
        )
    return user


def record_audit(session: Session, user_id: int | None, action: str, target: str = "", detail: dict[str, Any] | None = None) -> None:
    session.add(AuditLog(user_id=user_id, action=action, target=target, detail=detail or {}))
