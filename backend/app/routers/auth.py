from __future__ import annotations

from typing import Any

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..auth import (
    get_current_user,
    issue_dev_token,
    record_audit,
    sync_user_from_oauth_claims,
    user_view,
    verify_oauth_access_token,
)
from ..config import get_settings
from ..db import get_session
from ..integrations import mock_data
from ..models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


class DevLoginRequest(BaseModel):
    email: str


class OAuthExchangeRequest(BaseModel):
    code: str
    code_verifier: str
    redirect_uri: str


def _oauth_configured() -> bool:
    s = get_settings()
    return bool(
        s.oauth_client_id
        and s.oauth_authorize_url
        and s.oauth_token_url
        and s.oidc_issuer
        and s.oidc_audience
        and s.oidc_jwks_url
    )


@router.get("/config")
def auth_config() -> dict[str, Any]:
    s = get_settings()
    mode = s.auth_mode.lower()
    oauth_ready = _oauth_configured()
    return {
        "auth_mode": mode,
        "dev_login_enabled": mode in ("dev", "hybrid"),
        "oidc_configured": bool(s.oidc_issuer and s.oidc_audience and s.oidc_jwks_url),
        "oauth_configured": oauth_ready,
        "oauth_provider_name": s.oauth_provider_name,
        "oauth_client_id": s.oauth_client_id if oauth_ready else "",
        "oauth_authorize_url": s.oauth_authorize_url if oauth_ready else "",
        "oauth_logout_url": s.oauth_logout_url if oauth_ready else "",
        "oauth_scope": s.oauth_scope,
        "servicenow_mode": s.servicenow_mode,
        "dynatrace_mode": s.dynatrace_mode,
    }


@router.get("/users")
def list_dev_users(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    if get_settings().auth_mode.lower() not in ("dev", "hybrid"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Disabled outside dev/hybrid auth mode")
    roster_order = [row[0].lower() for row in mock_data.USERS]
    roster_set = set(roster_order)
    users = session.exec(select(User).order_by(col(User.id))).all()
    filtered = [u for u in users if u.email.lower() in roster_set]
    filtered.sort(key=lambda u: roster_order.index(u.email.lower()))
    return [user_view(u, session=session) for u in filtered]


@router.post("/dev-login")
def dev_login(body: DevLoginRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    if get_settings().auth_mode.lower() not in ("dev", "hybrid"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Dev login disabled in strict OAuth 2.0 mode")
    user = session.exec(select(User).where(User.email == body.email.strip().lower())).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    token = issue_dev_token(user)
    record_audit(session, user.id, "auth.dev_login", user.email, {"network_id": user.network_id})
    session.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_view(user, session=session),
    }


@router.post("/oauth/exchange")
async def oauth_exchange(
    body: OAuthExchangeRequest,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Exchange an OAuth 2.0 Authorization Code + PKCE verifier at PingFederate / Keycloak."""
    s = get_settings()
    if not _oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="OAuth 2.0 is not configured on the server.",
        )

    form: dict[str, str] = {
        "grant_type": "authorization_code",
        "client_id": s.oauth_client_id,
        "code": body.code,
        "redirect_uri": body.redirect_uri,
        "code_verifier": body.code_verifier,
    }
    if s.oauth_client_secret:
        form["client_secret"] = s.oauth_client_secret

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            token_resp = await client.post(
                s.oauth_token_url,
                data=form,
                headers={"Accept": "application/json"},
            )
            if token_resp.status_code >= 400:
                detail = token_resp.text[:300]
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"OAuth 2.0 token exchange failed ({token_resp.status_code}): {detail}",
                )
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OAuth 2.0 response missing access_token")

            # Verify RS256 OAuth 2.0 access token via JWKS
            claims = verify_oauth_access_token(access_token)

            # Optionally enrich with /idp/userinfo.openid (standard PingFederate pattern for CN groups)
            if s.oauth_userinfo_url:
                try:
                    ui_resp = await client.get(
                        s.oauth_userinfo_url,
                        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
                    )
                    if ui_resp.status_code == 200:
                        ui_claims = ui_resp.json()
                        if isinstance(ui_claims, dict):
                            claims = {**claims, **ui_claims}
                except httpx.HTTPError:
                    pass
    except HTTPException:
        raise
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid OAuth 2.0 token: {exc}") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not reach OAuth 2.0 provider at {s.oauth_token_url}: {exc}",
        ) from exc

    user, synced_teams = sync_user_from_oauth_claims(session, claims)
    record_audit(
        session,
        user.id,
        "auth.oauth2_login",
        user.network_id or user.email,
        {"network_id": user.network_id, "cn_groups": user.cn_groups, "synced_teams": synced_teams},
    )
    session.commit()

    return {
        "access_token": access_token,
        "id_token": token_data.get("id_token", ""),
        "token_type": "bearer",
        "user": user_view(user, session=session),
        "synced_teams": synced_teams,
    }


@router.get("/me")
def me(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return user_view(user, session=session)
