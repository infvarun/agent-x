"""Encrypted Credential Vault REST API (`/api/vault`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session

from ..auth import get_current_user, is_admin_user, record_audit
from ..db import get_session
from ..harness.vault import (
    VaultError,
    VaultPermissionError,
    create_vault_secret,
    delete_vault_secret,
    list_vault_secrets,
    update_vault_secret,
    vault_secret_view,
)
from ..models import User

router = APIRouter(prefix="/api/vault", tags=["vault"])


class CreateSecretRequest(BaseModel):
    name: str
    value: str
    slug: str | None = None
    secret_type: str = "password"
    description: str = ""
    scope: str = "app"  # user | app | team | global (admin-only)
    scope_team_id: int | None = None
    scope_app_id: int | None = None
    scope_env: str = ""


class UpdateSecretRequest(BaseModel):
    name: str | None = None
    value: str | None = None
    secret_type: str | None = None
    description: str | None = None
    scope: str | None = None
    scope_env: str | None = None


@router.get("")
def get_vault_secrets(
    team_id: int | None = Query(default=None),
    app_id: int | None = Query(default=None),
    env: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return list_vault_secrets(session, team_id=team_id, app_id=app_id, env=env, user_id=user.id)


@router.post("", status_code=status.HTTP_201_CREATED)
def post_vault_secret(
    body: CreateSecretRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = create_vault_secret(
            session,
            name=body.name,
            value=body.value,
            slug=body.slug,
            secret_type=body.secret_type,
            description=body.description,
            scope=body.scope,
            scope_team_id=body.scope_team_id,
            scope_app_id=body.scope_app_id,
            scope_env=body.scope_env,
            scope_user_id=user.id if body.scope == "user" else None,
            created_by=user.name,
            is_admin=is_admin_user(user),
        )
    except VaultPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except VaultError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        user.id,
        "vault.create",
        row.slug,
        {"name": row.name, "secret_type": row.secret_type, "scope": row.scope, "scope_env": row.scope_env},
    )
    session.commit()
    return vault_secret_view(row)


@router.patch("/{secret_id}")
def patch_vault_secret(
    secret_id: int,
    body: UpdateSecretRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = update_vault_secret(
            session,
            secret_id,
            name=body.name,
            value=body.value,
            secret_type=body.secret_type,
            description=body.description,
            scope=body.scope,
            scope_env=body.scope_env,
            actor_user_id=user.id,
            is_admin=is_admin_user(user),
        )
    except VaultPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except VaultError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    record_audit(
        session,
        user.id,
        "vault.rotate" if body.value else "vault.update",
        row.slug,
        {"rotated": bool(body.value)},
    )
    session.commit()
    return vault_secret_view(row)


@router.delete("/{secret_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_vault_secret(
    secret_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    try:
        slug = delete_vault_secret(
            session,
            secret_id,
            actor_user_id=user.id,
            is_admin=is_admin_user(user),
        )
    except VaultPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except VaultError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    record_audit(session, user.id, "vault.delete", slug)
    session.commit()
